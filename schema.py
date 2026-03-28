"""
schema.py — Pydantic models for document extraction data.

Commit: feat: add Pydantic schemas
"""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, field_validator
import re


class FinalOrderData(BaseModel):
    """Structured data extracted from NA Final Order PDFs."""

    village: Optional[str] = None
    survey_no: Optional[str] = None
    area_in_na_order: Optional[float] = None
    dated: Optional[str] = None
    na_order_no: Optional[str] = None
    source_file: Optional[str] = None

    @field_validator("area_in_na_order", mode="before")
    @classmethod
    def coerce_area(cls, v):
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return float(v)
        # Strip non-numeric chars (sqm, sq.m, etc.) then take first valid float token
        cleaned = re.sub(r"[^\d.]", " ", str(v)).strip()
        # Extract the first run of digits+dots that forms a valid float
        m = re.search(r"\d+(?:\.\d+)?", cleaned)
        return float(m.group()) if m else None

    @field_validator("survey_no", mode="before")
    @classmethod
    def normalise_survey(cls, v):
        if v is None:
            return None
        v = str(v).strip()
        # Lowercase any alphabetic suffix: 251/P2 -> 251/p2
        v = re.sub(r"([/\-])([A-Z]+)", lambda m: m.group(1) + m.group(2).lower(), v)
        v = re.sub(r"([A-Z]+)$", lambda m: m.group(1).lower(), v)
        return v

    @field_validator("dated", mode="before")
    @classmethod
    def normalise_date(cls, v):
        return _normalise_date(v)


class LeaseDeedData(BaseModel):
    """Structured data extracted from NA Lease Deed PDFs."""

    lease_deed_doc_no: Optional[str] = None
    lease_area: Optional[float] = None
    lease_start: Optional[str] = None
    source_file: Optional[str] = None

    @field_validator("lease_deed_doc_no", mode="before")
    @classmethod
    def clean_doc_no(cls, v):
        """Extract only the NNN/YYYY numeric token; strip OCR noise and surrounding text."""
        if v is None:
            return None
        v = str(v).strip()
        # Look for a pattern like 837/2025 anywhere in the string
        m = re.search(r"\b(\d{1,6}/\d{4})\b", v)
        if m:
            return m.group(1)
        # Fallback: digits-only token (e.g. just "837")
        m = re.search(r"\b(\d{3,6})\b", v)
        if m:
            return m.group(1)
        return v  # return as-is; still better than None

    @field_validator("lease_area", mode="before")
    @classmethod
    def coerce_area(cls, v):
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return float(v)
        cleaned = re.sub(r"[^\d.]", " ", str(v)).strip()
        m = re.search(r"\d+(?:\.\d+)?", cleaned)
        return float(m.group()) if m else None

    @field_validator("lease_start", mode="before")
    @classmethod
    def normalise_date(cls, v):
        return _normalise_date(v)


class CombinedRow(BaseModel):
    """One merged row in the final output report."""

    sr_no: int
    village: Optional[str] = None
    survey_no: Optional[str] = None
    area_in_na_order: Optional[float] = None
    dated: Optional[str] = None
    na_order_no: Optional[str] = None
    lease_deed_doc_no: Optional[str] = None
    lease_area: Optional[float] = None
    lease_start: Optional[str] = None

    # Traceability
    final_order_file: Optional[str] = None
    lease_deed_file: Optional[str] = None


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_MONTH_ABBR: dict[str, int] = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    # common long-form variants
    "january": 1, "february": 2, "march": 3, "april": 4,
    "june": 6, "july": 7, "august": 8, "september": 9,
    "october": 10, "november": 11, "december": 12,
}


def normalize_date(date_str: str) -> Optional[str]:
    """
    Public alias for _normalise_date — convert various date formats to DD/MM/YYYY.

    Handles:
      DD/MM/YYYY  D/M/YY  DD-MM-YYYY  (numeric separators)
      YYYY-MM-DD            (ISO)
      YYYY-MM               (year-month only → 01/MM/YYYY)
      May-25  May-2025      (month-abbr + year)
      28 May 2025           (day month-name year)
    """
    return _normalise_date(date_str)


def _normalise_date(v) -> Optional[str]:
    """Normalise various date strings to DD/MM/YYYY."""
    if v is None:
        return None
    v = str(v).strip()
    if not v:
        return None

    # DD/MM/YYYY or D/M/YY (numeric, any separator)
    m = re.match(r"^(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{2,4})$", v)
    if m:
        d, mo, y = m.groups()
        y = ("20" + y) if len(y) == 2 else y
        return f"{int(d):02d}/{int(mo):02d}/{y}"

    # YYYY-MM-DD (ISO)
    m = re.match(r"^(\d{4})[/\-\.](\d{1,2})[/\-\.](\d{1,2})$", v)
    if m:
        y, mo, d = m.groups()
        return f"{int(d):02d}/{int(mo):02d}/{y}"

    # YYYY-MM only (no day) → 01/MM/YYYY
    m = re.match(r"^(\d{4})[/\-\.](\d{1,2})$", v)
    if m:
        y, mo = m.groups()
        return f"01/{int(mo):02d}/{y}"

    # Month-abbr + 2-digit or 4-digit year: "May-25", "May-2025", "May/2025"
    m = re.match(r"^([A-Za-z]{3,9})[/\-\.\s]+(\d{2,4})$", v)
    if m:
        mon_str, yr = m.group(1).lower(), m.group(2)
        mo = _MONTH_ABBR.get(mon_str)
        if mo:
            yr = ("20" + yr) if len(yr) == 2 else yr
            return f"01/{mo:02d}/{yr}"

    # Day + month-name + year: "28 May 2025", "28-May-2025"
    m = re.match(r"^(\d{1,2})[/\-\.\s]+([A-Za-z]{3,9})[/\-\.\s]+(\d{2,4})$", v)
    if m:
        d, mon_str, yr = m.group(1), m.group(2).lower(), m.group(3)
        mo = _MONTH_ABBR.get(mon_str)
        if mo:
            yr = ("20" + yr) if len(yr) == 2 else yr
            return f"{int(d):02d}/{mo:02d}/{yr}"

    # Return as-is if no pattern matched
    return v
