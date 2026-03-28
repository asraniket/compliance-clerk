"""
extractor.py — LLM-powered field extraction with retry + schema enforcement.

Primary LLM provider: Groq (llama-3.1-8b-instant).
fix: switch LLM provider to Groq due to Gemini quota limitations
"""


from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

import config
from audit import log_extraction
from schema import FinalOrderData, LeaseDeedData

load_dotenv()

logger = logging.getLogger(__name__)

MAX_RETRIES = 3

# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

FINAL_ORDER_SYSTEM = (
    "You are a precise data extractor for Indian government land documents. "
    "Extract the following fields and return ONLY a valid JSON object — "
    "no markdown, no explanation, nothing else.\n\n"
    'JSON format:\n'
    '{\n'
    '  "village": "<village name, e.g. Rampura Mota>",\n'
    '  "survey_no": "<Survey No. / S.No. only — numeric, e.g. 257 or 251/p2>",\n'
    '  "area_in_na_order": <numeric value only>,\n'
    '  "dated": "<date as DD/MM/YYYY>",\n'
    '  "na_order_no": "<full NA order number string>"\n'
    '}\n\n'
    "Rules:\n"
    "- Carefully read the entire text before extracting\n"
    "- Village name usually appears near the top of the document — always extract it if present\n"
    "- survey_no: extract ONLY the Survey Number (also labelled Survey No. or S.No.)\n"
    "- survey_no MUST be a short numeric identifier, optionally followed by a slash and alphanumeric suffix (e.g. 257, 251/p2) — typically under 10 characters\n"
    "- survey_no: DO NOT extract document numbers, registration numbers, lease numbers, or any long alphanumeric strings\n"
    "- If the survey number cannot be found as a short numeric value, return null for survey_no\n"
    "- Values may appear in Gujarati or mixed language — extract them\n"
    "- Convert Gujarati digits to standard numbers if present (e.g. ૨ → 2)\n"
    "- Extract numeric values even if units (sq.m, sqm, etc.) are present — return the number only\n"
    "- Do not skip values due to formatting differences\n"
    "- Do not infer missing values\n"
    "- Extract only explicitly present data\n"
    "- If multiple values exist, select the official/legal value\n"
    "- Use null if not found\n"
    "- Return ONLY JSON"
)

LEASE_DEED_SYSTEM = (
    "You are a precise data extractor for Indian government land documents. "
    "Extract the following fields and return ONLY a valid JSON object — "
    "no markdown, no explanation, nothing else.\n\n"
    'JSON format:\n'
    '{\n'
    '  "lease_deed_doc_no": "<document registration number in format NNN/YYYY, e.g. 837/2025>",\n'
    '  "lease_area": <numeric value only>,\n'
    '  "lease_start": "<date DD/MM/YYYY>"\n'
    '}\n\n'
    "Rules:\n"
    "- Carefully read the entire text before extracting\n"
    "- lease_deed_doc_no: extract ONLY the numeric registration number (e.g. 837/2025) — ignore surrounding text, titles, or encoding noise\n"
    "- Values may appear in Gujarati or mixed language — extract them\n"
    "- Convert Gujarati digits to standard numbers if present (e.g. ૨ → 2)\n"
    "- Extract numeric values even if units (sq.m, sqm, etc.) are present — return the number only\n"
    "- Do not skip values due to formatting differences\n"
    "- Do not infer missing values\n"
    "- Extract only explicit values\n"
    "- Return null if not found\n"
    "- Return ONLY JSON"
)

REPAIR_SUFFIX = "\n\nYour response was not valid JSON. Return ONLY the JSON object."

# ---------------------------------------------------------------------------
# Survey number normalisation (Gujarati digits → ASCII)
# ---------------------------------------------------------------------------

_GUJ_DIGITS = {
    "૦": "0", "૧": "1", "૨": "2", "૩": "3", "૪": "4",
    "૫": "5", "૬": "6", "૭": "7", "૮": "8", "૯": "9",
}


def extract_survey_from_filename(filename: str) -> str | None:
    """
    Deterministically extract a survey number from the PDF filename.

    Handles all known filename patterns without hardcoding values:
      "257 FINAL ORDER.pdf"               → "257"
      "251-p2 FINAL ORDER.pdf"            → "251/p2"   (hyphen normalised → slash)
      "S.No.-251p2 Lease Deed No.-141.pdf"→ "251/p2"   (letter suffix joined with slash)
      "S.No.-257 Lease Deed No.-837.pdf"  → "257"
    """
    name = Path(filename).stem.lower().replace("-", "/")

    # digits/letter-suffix already separated by slash: 251/p2
    m = re.search(r'\b(\d{2,4}/[a-z][a-z0-9]*)\b', name)
    if m:
        return m.group(1)

    # digits immediately followed by letter-suffix (no separator): 251p2 → 251/p2
    m = re.search(r'\b(\d{2,4})([a-z][a-z0-9]*)\b', name)
    if m:
        return f"{m.group(1)}/{m.group(2)}"

    # plain number: 257
    m = re.search(r'\b(\d{2,4})\b', name)
    if m:
        return m.group(1)

    return None


def is_valid_survey_no(s: str) -> bool:
    """
    Return True only for genuine survey numbers.

    Valid:   "257", "255", "251/p2", "100/A"
    Invalid: "bhk/102022/oem-24/k", "837/2025", long alphanumeric strings
    """
    if not s:
        return False
    # Must be: digits, optionally followed by ONE slash + suffix that STARTS with a letter
    # (e.g. 251/p2, 100/A) — this rejects registration numbers like 837/2025 whose
    # suffix is purely numeric, and rejects long strings via the length guard.
    return bool(re.match(r'^\d+(/[a-z][a-z0-9]*)?$', s.lower())) and len(s) < 10


def normalize_survey_no(s: str) -> str:
    """
    Normalise a survey number string so Gujarati-digit variants merge correctly.

    Steps:
      1. Lowercase + strip whitespace
      2. Replace Gujarati digits with ASCII equivalents
         e.g. "251/p૨" → "251/p2"
    """
    if not s:
        return s
    s = s.lower().strip().replace(" ", "")
    for guj, asc in _GUJ_DIGITS.items():
        s = s.replace(guj, asc)
    return s

# ---------------------------------------------------------------------------
# Null fallback dictionaries
# ---------------------------------------------------------------------------

NULL_FINAL_ORDER: dict[str, Any] = {
    "village": None,
    "survey_no": None,
    "area_in_na_order": None,
    "dated": None,
    "na_order_no": None,
}

NULL_LEASE_DEED: dict[str, Any] = {
    "lease_deed_doc_no": None,
    "lease_area": None,
    "lease_start": None,
}

# ---------------------------------------------------------------------------
# Response cache (in-memory, keyed by content hash)
# ---------------------------------------------------------------------------

_cache: dict[str, dict[str, Any]] = {}


def _cache_key(doc_type: str, text: str) -> str:
    import hashlib
    return hashlib.sha256(f"{doc_type}::{text}".encode()).hexdigest()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_final_order(text: str, source_file: str) -> FinalOrderData:
    """
    Extract fields from a Final Order document via the configured LLM.

    Returns a validated FinalOrderData (fields may be null on failure).
    Falls back to filename-based survey_no extraction if LLM misses it.
    """
    raw = _call_llm(
        system=FINAL_ORDER_SYSTEM,
        text=text,
        doc_type="final_order",
        null_fallback=NULL_FINAL_ORDER,
        source_file=source_file,
    )

    # --- Hybrid survey number selection ---
    # 1. Deterministic source: filename (always available, never hallucinated)
    filename_survey = normalize_survey_no(extract_survey_from_filename(source_file) or "")
    # 2. LLM source: may be correct, wrong, or absent
    llm_survey = normalize_survey_no(raw.get("survey_no") or "")

    # Prefer LLM value when it passes validation; fall back to filename otherwise
    if is_valid_survey_no(llm_survey):
        survey_no = llm_survey
    else:
        survey_no = filename_survey or None

    logger.info(
        "[survey] file=%s  filename=%s  llm=%s  final=%s",
        source_file,
        filename_survey or "n/a",
        llm_survey or "n/a",
        survey_no or "n/a",
    )

    raw["survey_no"] = survey_no

    raw["source_file"] = source_file
    return FinalOrderData(**raw)


def extract_lease_deed(text: str, source_file: str) -> LeaseDeedData:
    """
    Extract fields from a Lease Deed document via the configured LLM.
    """
    raw = _call_llm(
        system=LEASE_DEED_SYSTEM,
        text=text,
        doc_type="lease_deed",
        null_fallback=NULL_LEASE_DEED,
        source_file=source_file,
    )
    raw["source_file"] = source_file
    return LeaseDeedData(**raw)


# ---------------------------------------------------------------------------
# LLM caller — Groq
# ---------------------------------------------------------------------------

def _call_groq(prompt: str) -> str:
    """Send a prompt to Groq and return the raw text response."""
    import os
    import time
    from groq import Groq

    time.sleep(2)  # avoid 429 rate-limit errors on free tier
    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    chat_completion = client.chat.completions.create(
        model=config.GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    return chat_completion.choices[0].message.content


def call_llm(prompt: str) -> str:
    """Dispatch prompt to Groq."""
    return _call_groq(prompt)


# ---------------------------------------------------------------------------
# Core LLM call with retry
# ---------------------------------------------------------------------------

def _call_llm(
    system: str,
    text: str,
    doc_type: str,
    null_fallback: dict[str, Any],
    source_file: str,
) -> dict[str, Any]:
    """
    Build the full prompt, dispatch to call_llm(), parse JSON, retry on failure.
    Caches results to avoid duplicate API calls.
    """
    ck = _cache_key(doc_type, text)
    if ck in _cache:
        logger.debug("[cache] HIT for %s (%s)", source_file, doc_type)
        return _cache[ck]

    # Combine system instructions + document text into a single user prompt
    # (Gemini/Groq don't use a separate system role in the same way as Anthropic)
    base_prompt = (
        f"{system}\n\n"
        f"Document text:\n\n{text}"
    )
    prompt = base_prompt
    retry = 0
    raw_response = ""
    parsed: dict[str, Any] | None = None

    while retry < MAX_RETRIES:
        if retry > 0:
            prompt = base_prompt + REPAIR_SUFFIX

        try:
            raw_response = call_llm(prompt).strip()
            parsed = _parse_json(raw_response)
        except Exception as exc:
            logger.error("[LLM] API error on %s: %s", source_file, exc)
            break

        if parsed is not None:
            break

        retry += 1
        logger.warning(
            "[LLM] JSON parse failed (attempt %d/%d) for %s",
            retry, MAX_RETRIES, source_file,
        )

    parsed_ok = parsed is not None
    log_extraction(
        source_file=source_file,
        doc_type=doc_type,
        prompt=prompt,
        raw_response=raw_response,
        parsed_ok=parsed_ok,
        retry_count=retry,
    )

    if not parsed_ok:
        logger.error("[LLM] Giving up on %s — returning null dict", source_file)
        return dict(null_fallback)

    result = {**null_fallback, **parsed}
    _cache[ck] = result
    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_json(text: str) -> dict[str, Any] | None:
    """Try to parse a JSON object from LLM output, stripping markdown fences."""
    # Strip markdown code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    text = text.strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    return None


def _survey_no_from_filename(filename: str) -> str | None:
    """
    Extract survey number from filename using regex patterns.

    Patterns handled:
      257 FINAL ORDER.pdf         → 257
      251-p2 FINAL ORDER.pdf      → 251/p2
      S.No.-257 Lease Deed ...    → 257
      ...251p2 Lease Deed ...     → 251/p2
    """
    name = Path(filename).stem

    # Pattern: digits followed by optional -p<n> or p<n>
    m = re.search(r"(\d{2,4})[.\-\s]*(p\d+)", name, re.IGNORECASE)
    if m:
        base, part = m.group(1), m.group(2).lower()
        return f"{base}/{part}"

    # Plain number
    m = re.search(r"\b(\d{2,4})\b", name)
    if m:
        return m.group(1)

    return None
