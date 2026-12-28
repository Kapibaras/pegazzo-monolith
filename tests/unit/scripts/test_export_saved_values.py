import uuid

from app.models import Document
from scripts.export_saved_values import differences, export


def _document(doc_type: str, extracted_fields: dict | None, *, analyzed: bool = True) -> Document:
    return Document(
        type=doc_type,
        url=f"private/driver/1/{uuid.uuid4()}.pdf",
        extracted_fields=extracted_fields,
        analysis_id=uuid.uuid4() if analyzed else None,
    )


class TestDifferences:
    """Only fields with a saved value that differs from the AI value are exported."""

    def test_corrected_field_is_exported_with_both_values(self):
        document = _document(
            "driver_license",
            {"license_number": {"value": "731045Z", "check": "unverified", "final": "7310452"}},
        )
        document.id = 7

        assert differences(document) == [
            {
                "document_id": 7,
                "type": "driver_license",
                "url": document.url,
                "field": "license_number",
                "ai_value": "731045Z",
                "ai_check": "unverified",
                "saved_value": "7310452",
            },
        ]

    def test_same_value_in_another_format_is_not_exported(self):
        fields = {
            "full_name": {"value": "Gloria Hernández", "check": "pass", "final": "GLORIA HERNANDEZ"},
            "total_amount": {"value": "950.00", "check": "pass", "final": 950},
        }

        assert differences(_document("proof_of_address", fields)) == []

    def test_field_without_saved_value_is_not_exported(self):
        fields = {"address": {"value": "C. JUAREZ 12", "check": "pass", "final": None}, "legacy": "value"}

        assert differences(_document("proof_of_address", fields)) == []

    def test_saved_value_the_ai_did_not_read_is_exported(self):
        document = _document("driver_license", {"issue_date": {"value": None, "check": None, "final": "2025-01-15"}})

        assert [(row["field"], row["ai_value"], row["saved_value"]) for row in differences(document)] == [
            ("issue_date", None, "2025-01-15"),
        ]


class TestExport:
    """Reads only analyzed documents with stored fields, optionally of one type."""

    def test_reads_analyzed_documents_only(self, analysis_db):
        corrected = {"license_number": {"value": "1", "check": "pass", "final": "2"}}
        analysis_db.add_all(
            [
                _document("driver_license", corrected),
                _document("driver_license", corrected, analyzed=False),
                _document("driver_license", None),
                _document("ine", {"curp": {"value": "A", "check": "pass", "final": "B"}}),
            ],
        )
        analysis_db.commit()

        read, rows = export(analysis_db)

        assert read == 2
        assert [(row["type"], row["field"]) for row in rows] == [("driver_license", "license_number"), ("ine", "curp")]

    def test_filters_by_type(self, analysis_db):
        analysis_db.add_all(
            [
                _document("driver_license", {"license_number": {"value": "1", "check": "pass", "final": "2"}}),
                _document("ine", {"curp": {"value": "A", "check": "pass", "final": "B"}}),
            ],
        )
        analysis_db.commit()

        read, rows = export(analysis_db, "ine")

        assert read == 1
        assert [row["field"] for row in rows] == ["curp"]
