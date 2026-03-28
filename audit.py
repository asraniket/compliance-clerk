"""
audit.py — Audit logging to SQLite + JSONL.

Commit: feat: add audit logging (SQLite + JSONL)

Table: llm_logs(id, timestamp, source_file, doc_type, prompt, raw_response, parsed_ok, retry_count)
JSONL:  output/audit_log.jsonl
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "compliance_audit.db"
JSONL_PATH = Path(__file__).parent / "output" / "audit_log.jsonl"

_conn: sqlite3.Connection | None = None


def _get_connection() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        _init_db(_conn)
    return _conn


def _init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_logs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp    TEXT NOT NULL,
            source_file  TEXT NOT NULL,
            doc_type     TEXT NOT NULL,
            prompt       TEXT,
            raw_response TEXT,
            parsed_ok    INTEGER NOT NULL DEFAULT 0,
            retry_count  INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()


def log_extraction(
    source_file: str,
    doc_type: str,
    prompt: str,
    raw_response: str,
    parsed_ok: bool,
    retry_count: int,
) -> None:
    """
    Persist one LLM call to both the SQLite DB and the JSONL audit file.

    Args:
        source_file:   Filename of the PDF being processed.
        doc_type:      "final_order" | "lease_deed".
        prompt:        Full prompt sent to the LLM.
        raw_response:  Raw text received from the LLM.
        parsed_ok:     Whether JSON parsing succeeded.
        retry_count:   Number of retries performed.
    """
    ts = datetime.now(timezone.utc).isoformat()

    # SQLite
    try:
        conn = _get_connection()
        conn.execute(
            """
            INSERT INTO llm_logs
                (timestamp, source_file, doc_type, prompt, raw_response, parsed_ok, retry_count)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (ts, source_file, doc_type, prompt, raw_response, int(parsed_ok), retry_count),
        )
        conn.commit()
    except Exception as exc:
        logger.error("[audit] SQLite write failed: %s", exc)

    # JSONL
    try:
        JSONL_PATH.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": ts,
            "source_file": source_file,
            "doc_type": doc_type,
            "parsed_ok": parsed_ok,
            "retry_count": retry_count,
            "raw_response_snippet": raw_response[:300] if raw_response else "",
        }
        with JSONL_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.error("[audit] JSONL write failed: %s", exc)


def close() -> None:
    """Close the SQLite connection gracefully."""
    global _conn
    if _conn is not None:
        _conn.close()
        _conn = None
