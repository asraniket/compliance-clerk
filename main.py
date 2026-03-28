"""
main.py — The Compliance Clerk pipeline entry point.

Commit: feat: build main pipeline with merging and progress tracking

Pipeline:
  1. Scan files/
  2. Classify documents (Final Order / Lease Deed)
  3. Extract text (with OCR fallback)
  4. Call LLM extractor
  5. Validate via Pydantic schemas
  6. Normalise data
  7. Merge on survey_no
  8. Assign sequential sr_no
  9. Export Excel + CSV
  10. Log everything + print summary
"""


from __future__ import annotations

import logging
import re
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
from tqdm import tqdm

# Local modules
import audit
import extractor as ext
import exporter
from extractor import normalize_survey_no
from ocr import extract_text, MAX_LEASE_PAGES
from schema import CombinedRow, FinalOrderData, LeaseDeedData

load_dotenv()

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("output/pipeline.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("main")

FILES_DIR = Path(__file__).parent / "files"
OUTPUT_DIR = Path(__file__).parent / "output"

# ---------------------------------------------------------------------------
# Document classification
# ---------------------------------------------------------------------------

# Keywords that appear in Lease Deed content
LEASE_DEED_KEYWORDS = {
    "lease deed", "lease agreement", "lessees", "lessor", "annual rent",
    "stamp duty", "registration", "lessee", "sub-lease",
}

FINAL_ORDER_KEYWORDS = {
    "final order", "na order", "non-agricultural", "collector",
    "mamlatdar", "granted", "district", "taluka",
}


def classify_by_filename(name: str) -> str | None:
    """
    Classify PDF by filename alone.
    Returns "final_order", "lease_deed", or None.
    """
    lower = name.lower()
    if "final order" in lower:
        return "final_order"
    if "lease deed" in lower or "lease" in lower:
        return "lease_deed"
    return None


def classify_by_content(text: str) -> str | None:
    """Confirm or override filename classification using content keywords."""
    lower = text.lower()
    lease_hits = sum(1 for kw in LEASE_DEED_KEYWORDS if kw in lower)
    order_hits = sum(1 for kw in FINAL_ORDER_KEYWORDS if kw in lower)
    if lease_hits > order_hits:
        return "lease_deed"
    if order_hits >= lease_hits and order_hits > 0:
        return "final_order"
    return None


# ---------------------------------------------------------------------------
# Filename-based survey number extraction (fallback)
# ---------------------------------------------------------------------------

def survey_no_from_filename(name: str) -> str | None:
    """Return survey number extracted from filename; None if not found."""
    stem = Path(name).stem
    m = re.search(r"(\d{2,4})[.\-\s]*(p\d+)", stem, re.IGNORECASE)
    if m:
        return f"{m.group(1)}/{m.group(2).lower()}"
    m = re.search(r"\b(\d{2,4})\b", stem)
    if m:
        return m.group(1)
    return None


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    pdf_files = sorted(FILES_DIR.glob("*.pdf"))
    if not pdf_files:
        logger.warning("No PDF files found in %s", FILES_DIR)
        print(f"\nNo PDF files found in {FILES_DIR}. Place documents there and retry.")
        return

    logger.info("Found %d PDF file(s) in %s", len(pdf_files), FILES_DIR)

    final_orders: list[FinalOrderData] = []
    lease_deeds: list[LeaseDeedData] = []

    # Stats
    total = len(pdf_files)
    successes = 0
    failures = 0
    missing_fields: dict[str, list[str]] = defaultdict(list)
    fallback_used: list[str] = []

    # -----------------------------------------------------------------------
    # Phase 1: Extract + classify
    # -----------------------------------------------------------------------
    print(f"\n{'='*60}")
    print("  The Compliance Clerk — Extraction Phase")
    print(f"{'='*60}")

    for pdf_path in tqdm(pdf_files, desc="Processing PDFs", unit="file"):
        fname = pdf_path.name
        logger.info("Processing: %s", fname)

        # --- Classify by filename first ---
        doc_type = classify_by_filename(fname)

        # --- Extract text (page limit for lease deeds) ---
        try:
            if doc_type == "lease_deed":
                text = extract_text(str(pdf_path), max_pages=MAX_LEASE_PAGES)
            else:
                text = extract_text(str(pdf_path), max_pages=5)
        except Exception as exc:
            logger.error("Text extraction failed for %s: %s", fname, exc)
            failures += 1
            continue

        # --- Refine classification via content if ambiguous ---
        if doc_type is None:
            doc_type = classify_by_content(text) or "unknown"
            logger.info("Content-based classification for %s → %s", fname, doc_type)

        # --- Call LLM ---
        try:
            if doc_type == "final_order":
                data: FinalOrderData | LeaseDeedData = ext.extract_final_order(text, fname)
                # Filename fallback for survey_no
                if not data.survey_no:
                    fb = survey_no_from_filename(fname)
                    if fb:
                        data.survey_no = fb
                        fallback_used.append(fname)
                        logger.warning(
                            "[fallback] survey_no from filename for %s → %s", fname, fb
                        )
                _check_missing(data, fname, missing_fields)
                final_orders.append(data)  # type: ignore[arg-type]
                successes += 1

            elif doc_type == "lease_deed":
                data = ext.extract_lease_deed(text, fname)
                _check_missing(data, fname, missing_fields)
                lease_deeds.append(data)  # type: ignore[arg-type]
                successes += 1

            else:
                logger.warning("Could not classify %s — skipping", fname)
                failures += 1

        except Exception as exc:
            logger.error("LLM extraction failed for %s: %s", fname, exc)
            failures += 1

    # -----------------------------------------------------------------------
    # Phase 2: Merge on survey_no
    # -----------------------------------------------------------------------
    print(f"\n{'='*60}")
    print("  Merging Final Orders + Lease Deeds by Survey No.")
    print(f"{'='*60}")

    combined_rows = _merge(final_orders, lease_deeds)

    if not combined_rows:
        logger.warning("No rows to export — check extraction results.")
        print("\nNothing to export. Check output/pipeline.log for details.")
    else:
        exporter.export(combined_rows, OUTPUT_DIR)

    # -----------------------------------------------------------------------
    # Phase 3: Summary
    # -----------------------------------------------------------------------
    _print_summary(
        total=total,
        successes=successes,
        failures=failures,
        missing_fields=missing_fields,
        fallback_used=fallback_used,
        combined_rows=combined_rows,
    )

    audit.close()


# ---------------------------------------------------------------------------
# Merge logic
# ---------------------------------------------------------------------------

def _merge(
    final_orders: list[FinalOrderData],
    lease_deeds: list[LeaseDeedData],
) -> list[CombinedRow]:
    """
    Join Final Orders and Lease Deeds on survey_no.
    Rows without a matching counterpart are still included (partial rows).
    """
    # Index lease deeds by survey_no extracted from source filename
    lease_index: dict[str, LeaseDeedData] = {}
    for ld in lease_deeds:
        key = survey_no_from_filename(ld.source_file or "") or ""
        if key:
            lease_index[_normalise_key(key)] = ld
        else:
            logger.warning("Cannot determine survey_no for lease deed: %s", ld.source_file)

    rows: list[CombinedRow] = []
    matched_keys: set[str] = set()

    for fo in final_orders:
        key = _normalise_key(fo.survey_no or "")
        ld = lease_index.get(key)

        if ld:
            matched_keys.add(key)
        else:
            logger.warning("No matching Lease Deed for survey_no=%s (file=%s)", fo.survey_no, fo.source_file)

        rows.append(CombinedRow(
            sr_no=0,  # assigned below
            village=fo.village,
            survey_no=fo.survey_no,
            area_in_na_order=fo.area_in_na_order,
            dated=fo.dated,
            na_order_no=fo.na_order_no,
            lease_deed_doc_no=ld.lease_deed_doc_no if ld else None,
            lease_area=ld.lease_area if ld else None,
            lease_start=ld.lease_start if ld else None,
            final_order_file=fo.source_file,
            lease_deed_file=ld.source_file if ld else None,
        ))

    # Unmatched lease deeds → append as partial rows
    for key, ld in lease_index.items():
        if key not in matched_keys:
            logger.warning("Lease Deed has no matching Final Order: %s", ld.source_file)
            rows.append(CombinedRow(
                sr_no=0,
                survey_no=survey_no_from_filename(ld.source_file or ""),
                lease_deed_doc_no=ld.lease_deed_doc_no,
                lease_area=ld.lease_area,
                lease_start=ld.lease_start,
                lease_deed_file=ld.source_file,
            ))

    # Sort by survey_no numerically, assign sr_no
    rows.sort(key=_sort_key)
    for idx, row in enumerate(rows, start=1):
        row.sr_no = idx

    return rows


def _normalise_key(s: str) -> str:
    """Lowercase, convert Gujarati digits, strip separators for merge matching."""
    s = normalize_survey_no(s)        # Gujarati digits → ASCII, lowercase
    s = re.sub(r"[\s\-.]", "", s)    # strip separators
    return s


def _sort_key(row: CombinedRow) -> tuple:
    sno = row.survey_no or "9999"
    m = re.match(r"(\d+)(.*)", sno)
    if m:
        return (int(m.group(1)), m.group(2))
    return (9999, sno)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _check_missing(data: FinalOrderData | LeaseDeedData, fname: str, tracker: dict) -> None:
    """Record which fields came back as None."""
    for field, value in data.model_dump().items():
        if field == "source_file":
            continue
        if value is None:
            tracker[fname].append(field)


def _print_summary(
    total: int,
    successes: int,
    failures: int,
    missing_fields: dict,
    fallback_used: list[str],
    combined_rows: list[CombinedRow],
) -> None:
    print(f"\n{'='*60}")
    print("  FINAL SUMMARY")
    print(f"{'='*60}")
    print(f"  Total files processed    : {total}")
    print(f"  Successful extractions   : {successes}")
    print(f"  Failed extractions       : {failures}")
    print(f"  Combined output rows     : {len(combined_rows)}")
    print(f"  Filename fallback used   : {len(fallback_used)}")

    if fallback_used:
        print("\n  Files where filename fallback was used:")
        for f in fallback_used:
            print(f"    - {f}")

    if missing_fields:
        print("\n  Missing fields per document:")
        for fname, fields in missing_fields.items():
            print(f"    {fname}: {', '.join(fields)}")
    else:
        print("\n  No missing fields detected.")

    print(f"{'='*60}\n")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    run()
