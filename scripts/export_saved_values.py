"""Export the fields where the value a person saved differs from the value the AI read (PGZ-166).

Usage:
    python -m scripts.export_saved_values <output.json> [--type driver_license]

Reads the analyzed documents of the database in a read-only transaction (`extracted_fields` stores
`{field: {"value", "check", "final"}}`) and writes one entry per differing field: document id,
type, file key, field, AI value, AI check and saved value. The output holds personal data: keep it outside the
repository, like the regression samples. Only the counts are printed. PostgreSQL only.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models.document import Document
from scripts.doc_regression import same_value


def differences(document: Document) -> list[dict[str, Any]]:
    """Return the fields of *document* whose saved value is set and differs from the value the AI read."""
    rows = []
    for name, entry in (document.extracted_fields or {}).items():
        if not isinstance(entry, dict) or entry.get("final") is None:
            continue
        if same_value(entry.get("final"), entry.get("value")):
            continue
        rows.append(
            {
                "document_id": document.id,
                "type": document.type,
                "url": document.url,
                "field": name,
                "ai_value": entry.get("value"),
                "ai_check": entry.get("check"),
                "saved_value": entry.get("final"),
            },
        )
    return rows


def export(db: Session, doc_type: str | None = None) -> tuple[int, list[dict[str, Any]]]:
    """Return how many analyzed documents were read and the differing fields among them."""
    query = db.query(Document).filter(Document.analysis_id.isnot(None))
    if doc_type:
        query = query.filter(Document.type == doc_type)
    documents = [document for document in query.order_by(Document.id).all() if isinstance(document.extracted_fields, dict)]
    return len(documents), [row for document in documents for row in differences(document)]


def main(argv: list[str]) -> int:
    """Write the differing fields to the output file and print the counts per type and field."""
    parser = argparse.ArgumentParser(description="Export the fields corrected by people as regression cases.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--type", dest="doc_type")
    args = parser.parse_args(argv)
    db = SessionLocal()
    try:
        db.execute(text("SET TRANSACTION READ ONLY"))
        read, rows = export(db, args.doc_type)
    finally:
        db.rollback()
        db.close()
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        counts[(row["type"], row["field"])] = counts.get((row["type"], row["field"]), 0) + 1
    print(f"documents read: {read}, differing fields: {len(rows)}")
    for (doc_type, name), count in sorted(counts.items()):
        print(f"{doc_type:<24} {name:<28} {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
