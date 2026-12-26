from io import BytesIO
from unittest.mock import PropertyMock, patch

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import IndirectObject, NameObject, NumberObject

from app.config import UPLOADS
from app.config.constants import ExtractionConfig
from app.documents.extraction.base import ExtractionFile
from app.documents.extraction.errors import ExtractionError, InputTooLargeError
from app.documents.extraction.pages import page_strategy, prepare_file, prepare_files, select_pages
from app.documents.registry import DEFAULT_MAX_PAGES, get_all_specs


class _CountReference(IndirectObject):
    def get_object(self):
        return NumberObject(5000)


class TestPageStrategyPerType:
    """Configured pages per type."""

    @pytest.mark.parametrize(
        ("doc_type", "total", "expected"),
        [
            ("amortization_table", 6, [0, 5]),
            ("credit_contract", 8, [0, 1, 7]),
            ("insurance_policy", 7, [0, 1]),
            ("ine", 2, [0, 1]),
            ("circulation_card", 3, [0, 1, 2]),
            ("invoice", 5, [0, 1, 2]),
            ("invoice_letter", 5, [0, 1, 2]),
            ("tax_status_certificate", 4, [0, 1, 2]),
        ],
    )
    def test_pages_kept(self, doc_type, total, expected):
        assert select_pages(total, page_strategy(doc_type)) == expected

    @pytest.mark.parametrize(
        ("total", "expected"),
        [(1, [0]), (2, [0, 1]), (3, [0, 1, 2])],
    )
    def test_first_two_plus_last_on_short_documents(self, total, expected):
        assert select_pages(total, {"first": 2, "last": 1}) == expected

    def test_unknown_type_uses_default(self):
        assert page_strategy("not_a_type") == ExtractionConfig.DEFAULT_PAGES

    @pytest.mark.parametrize("strategy", ["some", {"middle": 1}, {"first": 0}, {"first": -1}, None])
    def test_invalid_strategy(self, strategy):
        with pytest.raises(ValueError, match="Invalid page strategy"):
            select_pages(3, strategy)

    def test_every_registry_strategy_is_valid(self):
        for name in get_all_specs():
            assert select_pages(4, page_strategy(name)), name


class TestPrepareFile:
    """Images pass unchanged; PDFs are split with pypdf when the strategy drops pages."""

    def test_image_is_sent_unchanged(self, jpeg):
        prepared = prepare_file(ExtractionFile(jpeg, "image/jpeg"), {"first": 1})

        assert prepared.data == jpeg
        assert prepared.pages is None
        assert prepared.pages_sent == 1

    def test_pdf_is_split(self, pdf_factory):
        prepared = prepare_file(ExtractionFile(pdf_factory(8), "application/pdf"), {"first": 2, "last": 1})

        assert prepared.pages == [0, 1, 7]
        assert prepared.pages_sent == 3
        assert len(PdfReader(BytesIO(prepared.data)).pages) == 3

    def test_pdf_with_every_page_kept_is_sent_unchanged(self, pdf_factory):
        data = pdf_factory(2)

        prepared = prepare_file(ExtractionFile(data, "application/pdf"), "all")

        assert prepared.data == data
        assert prepared.pages is None
        assert prepared.pages_sent == 2

    def test_unreadable_pdf(self):
        with pytest.raises(ExtractionError, match="cannot be read"):
            prepare_file(ExtractionFile(b"not a pdf", "application/pdf"), "all")

    def test_any_read_error_becomes_extraction_error(self, pdf_factory):
        with (
            patch("app.documents.extraction.pages.PdfReader", side_effect=AttributeError("broken object")),
            pytest.raises(ExtractionError, match="cannot be read"),
        ):
            prepare_file(ExtractionFile(pdf_factory(2), "application/pdf"), "all")

    def test_any_split_error_becomes_extraction_error(self, pdf_factory):
        data = pdf_factory(5)

        with (
            patch("app.documents.extraction.pages.PdfWriter.add_page", side_effect=ValueError("Invalid page object")),
            pytest.raises(ExtractionError, match="cannot be read"),
        ):
            prepare_file(ExtractionFile(data, "application/pdf"), {"first": 2, "last": 1})

    def test_password_protected_pdf(self, pdf_factory):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(pdf_factory(1))))
        writer.encrypt("secret")
        out = BytesIO()
        writer.write(out)

        with pytest.raises(ExtractionError, match="password protected"):
            prepare_file(ExtractionFile(out.getvalue(), "application/pdf"), "all")

    def test_unsupported_content_type(self, jpeg):
        with pytest.raises(ExtractionError, match="Unsupported content type"):
            prepare_file(ExtractionFile(jpeg, "image/gif"), "all")

    def test_pdf_at_the_page_limit(self, pdf_factory):
        prepared = prepare_file(ExtractionFile(pdf_factory(5), "application/pdf"), {"first": 2}, max_pages=5)

        assert prepared.pages == [0, 1]

    def test_pdf_over_the_page_limit(self, pdf_factory):
        with pytest.raises(InputTooLargeError, match="6 pages, over the limit of 5"):
            prepare_file(ExtractionFile(pdf_factory(6), "application/pdf"), {"first": 2}, max_pages=5)

    def test_default_page_limit(self, pdf_factory):
        with pytest.raises(InputTooLargeError, match=f"over the limit of {DEFAULT_MAX_PAGES}"):
            prepare_file(ExtractionFile(pdf_factory(DEFAULT_MAX_PAGES + 1), "application/pdf"), "all")

    def test_hostile_pdf_is_rejected_by_its_declared_count_without_reading_the_pages(self, pdf_factory):
        data = pdf_factory(5000)

        with (
            patch("app.documents.extraction.pages.PdfReader.pages", new_callable=PropertyMock) as pages,
            pytest.raises(InputTooLargeError, match="5000 pages"),
        ):
            prepare_file(ExtractionFile(data, "application/pdf"), {"first": 3}, max_pages=5)
        pages.assert_not_called()

    def test_declared_count_behind_a_reference_is_resolved(self, pdf_factory):
        reader = PdfReader(BytesIO(pdf_factory(2)))
        reader.trailer["/Root"]["/Pages"][NameObject("/Count")] = _CountReference(1, 0, reader)

        with (
            patch("app.documents.extraction.pages.PdfReader", return_value=reader),
            patch.object(PdfReader, "pages", new_callable=PropertyMock) as pages,
            pytest.raises(InputTooLargeError, match="5000 pages"),
        ):
            prepare_file(ExtractionFile(b"%PDF", "application/pdf"), {"first": 3}, max_pages=5)
        pages.assert_not_called()

    def test_understated_count_is_checked_against_the_real_pages(self, pdf_factory):
        reader = PdfReader(BytesIO(pdf_factory(8)))
        reader.trailer["/Root"]["/Pages"][NameObject("/Count")] = NumberObject(1)

        with (
            patch("app.documents.extraction.pages.PdfReader", return_value=reader),
            pytest.raises(InputTooLargeError, match="8 pages, over the limit of 5"),
        ):
            prepare_file(ExtractionFile(b"%PDF", "application/pdf"), {"first": 3}, max_pages=5)


class TestPrepareFiles:
    """The files of one analysis share the inline request limit."""

    def test_uses_the_type_page_limit(self, pdf_factory):
        with pytest.raises(InputTooLargeError, match="over the limit of 5"):
            prepare_files([ExtractionFile(pdf_factory(6), "application/pdf")], "ine")

    def test_uses_the_type_strategy(self, pdf_factory):
        prepared = prepare_files([ExtractionFile(pdf_factory(5), "application/pdf")], "insurance_policy")

        assert prepared[0].pages == [0, 1]

    def test_two_ine_parts(self, jpeg):
        prepared = prepare_files([ExtractionFile(jpeg, "image/jpeg"), ExtractionFile(jpeg, "image/png")], "ine")

        assert [p.mime_type for p in prepared] == ["image/jpeg", "image/png"]

    def test_empty_file(self, jpeg):
        with pytest.raises(ExtractionError, match="File 1 is empty"):
            prepare_files([ExtractionFile(jpeg, "image/jpeg"), ExtractionFile(b"", "image/jpeg")], "ine")

    def test_file_over_the_document_limit(self, jpeg):
        with (
            patch.object(UPLOADS, "MAX_DOCUMENT_BYTES", len(jpeg) - 1),
            pytest.raises(InputTooLargeError, match="File 0 has"),
        ):
            prepare_files([ExtractionFile(jpeg, "image/jpeg")], "ine")

    def test_file_at_the_document_limit(self, jpeg):
        with patch.object(UPLOADS, "MAX_DOCUMENT_BYTES", len(jpeg)):
            assert len(prepare_files([ExtractionFile(jpeg, "image/jpeg")], "ine")) == 1

    def test_over_the_inline_limit(self, jpeg):
        with (
            patch.object(ExtractionConfig, "INLINE_REQUEST_MAX_BYTES", len(jpeg) * 2 - 1),
            pytest.raises(InputTooLargeError, match="inline limit"),
        ):
            prepare_files([ExtractionFile(jpeg, "image/jpeg"), ExtractionFile(jpeg, "image/jpeg")], "ine")
