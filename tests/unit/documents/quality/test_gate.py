from io import BytesIO
from unittest.mock import patch

import pypdfium2 as pdfium
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from app.documents.quality import QualityResult, get_quality_gate
from app.documents.quality.gate import DocumentQualityGate, format_class
from tests.unit.documents.quality.fixtures import encode, scanned_pdf, text_page, text_pdf

DETECT = "app.documents.quality.orientation.detect"


@pytest.fixture
def gate():
    return DocumentQualityGate()


def _upright():
    return patch(DETECT, return_value=(0, 0.99))


class TestImages:
    """Image checks on synthetic pages."""

    def test_good_photo_passes_unchanged(self, gate):
        data = encode(text_page())
        with _upright():
            result = gate.check(data, "image/jpeg", "invoice")

        assert result.status == "ok"
        assert result.reasons == []
        assert result.data == data
        assert result.mime_type == ""
        assert result.metrics["class"] == "page"
        assert result.metrics["text_tiles"] >= 6
        assert result.metrics["rotated"] is False

    def test_blank_image_is_document_not_found(self, gate):
        result = gate.check(encode(Image.new("RGB", (1200, 1600), "white")), "image/jpeg", "invoice")

        assert result.reasons == ["document_not_found"]
        assert result.metrics["sharpness_p90"] is None

    def test_near_black_image_is_too_dark(self, gate):
        result = gate.check(encode(text_page(background=0, ink=70), "PNG"), "image/png", "invoice")

        assert result.reasons == ["too_dark"]

    def test_strong_blur_is_blurry(self, gate):
        result = gate.check(encode(text_page(blur=6)), "image/jpeg", "invoice")

        assert result.reasons == ["blurry"]
        assert result.metrics["sharpness_p90"] < 1.0

    def test_every_reason_is_reported_in_priority_order(self, gate):
        result = gate.check(encode(text_page(background=0, ink=120, blur=2.5), "PNG"), "image/png", "invoice")

        assert result.reasons == ["too_dark", "blurry"]

    def test_rejected_file_skips_the_orientation_model(self, gate):
        with patch(DETECT) as detect:
            gate.check(encode(text_page(blur=6)), "image/jpeg", "invoice")

        detect.assert_not_called()

    def test_near_black_frame_is_also_too_dark(self, gate):
        result = gate.check(encode(Image.new("RGB", (1200, 1600), (5, 5, 5))), "image/jpeg", "invoice")

        assert result.reasons == ["document_not_found", "too_dark"]

    def test_large_jpeg_is_decoded_with_draft_mode(self, gate):
        data = encode(text_page(size=(6000, 8000)))
        with _upright():
            result = gate.check(data, "image/jpeg", "invoice")

        assert result.status == "ok"
        assert (result.metrics["width"], result.metrics["height"]) == (3000, 4000)

    def test_corrupt_file_is_unreadable(self, gate):
        result = gate.check(b"not an image", "image/png", "ine")

        assert result.reasons == ["unreadable"]
        assert result.metrics["error"] == "UnidentifiedImageError"

    def test_png_over_the_pixel_cap_is_unreadable_without_decoding(self, gate):
        data = encode(Image.new("L", (5000, 4000), 255), "PNG")

        with patch("app.documents.quality.image.Image.Image.load") as load:
            result = gate.check(data, "image/png", "invoice")

        assert result.reasons == ["unreadable"]
        load.assert_not_called()

    def test_transparent_background_is_measured_on_white(self, gate):
        page = text_page().convert("L")
        transparent = Image.new("RGBA", page.size, (0, 0, 0, 0))
        transparent.putalpha(Image.eval(page, lambda value: 255 - value))
        with _upright():
            result = gate.check(encode(transparent, "PNG"), "image/png", "invoice")

        assert result.status == "ok"

    def test_cmyk_jpeg_is_read(self, gate):
        with _upright():
            result = gate.check(encode(text_page().convert("CMYK")), "image/jpeg", "invoice")

        assert result.status == "ok"

    def test_card_types_use_the_card_class(self):
        assert format_class("ine") == "card"
        assert format_class("circulation_card") == "card"
        assert format_class("driver_license") == "card"
        assert format_class("insurance_policy") == "page"

    def test_unexpected_error_lets_the_file_through(self, gate, caplog):
        data = encode(text_page())
        with patch("app.documents.quality.gate.measure", side_effect=RuntimeError("bug")):
            result = gate.check(data, "image/jpeg", "invoice")

        assert result.status == "ok"
        assert result.data == data
        assert result.metrics["error"] == "unexpected"
        assert "Quality gate failed unexpectedly" in caplog.text


class TestOrientation:
    """Photos are turned upright: EXIF always, content only when the model is confident."""

    def test_exif_orientation_is_applied(self, gate):
        exif = Image.Exif()
        exif[0x0112] = 6
        data = encode(text_page(size=(1600, 1200)), exif=exif)
        with _upright():
            result = gate.check(data, "image/png", "invoice")

        assert result.mime_type == "image/jpeg"
        assert result.metrics["exif_rotated"] is True
        assert Image.open(BytesIO(result.data)).size == (1200, 1600)

    def test_invalid_exif_orientation_is_ignored(self, gate):
        exif = Image.Exif()
        exif[0x0112] = 9
        data = encode(text_page(), exif=exif)
        with _upright():
            result = gate.check(data, "image/jpeg", "invoice")

        assert result.data == data
        assert result.metrics["exif_rotated"] is False

    def test_exif_and_model_rotations_add_up(self, gate):
        exif = Image.Exif()
        exif[0x0112] = 6
        data = encode(text_page(size=(1600, 1200)), exif=exif)
        with patch(DETECT, return_value=(90, 0.95)):
            result = gate.check(data, "image/jpeg", "invoice")

        assert result.metrics["exif_rotated"] is True
        assert result.metrics["rotated"] is True
        assert Image.open(BytesIO(result.data)).size == (1600, 1200)

    def test_confident_rotation_is_applied(self, gate):
        data = encode(text_page(), "PNG")
        with patch(DETECT, return_value=(90, 0.95)):
            result = gate.check(data, "image/png", "invoice")

        assert result.mime_type == "image/jpeg"
        assert result.metrics["rotated"] is True
        assert Image.open(BytesIO(result.data)).size == (1600, 1200)

    def test_unsure_rotation_is_not_applied(self, gate):
        data = encode(text_page(), "PNG")
        with patch(DETECT, return_value=(90, 0.5)):
            result = gate.check(data, "image/png", "invoice")

        assert result.data == data
        assert result.mime_type == ""
        assert result.metrics["angle"] == 90
        assert result.metrics["rotated"] is False

    def test_output_long_side_is_capped(self, gate):
        data = encode(text_page(size=(2500, 5000)), "PNG")
        with patch(DETECT, return_value=(180, 0.99)):
            result = gate.check(data, "image/png", "invoice")

        assert max(Image.open(BytesIO(result.data)).size) == 4096

    def test_real_model_finds_a_sideways_page(self):
        from app.documents.quality.orientation import detect

        angle, confidence = detect(text_page().rotate(90, expand=True))

        assert angle == 270
        assert 0 <= confidence <= 1


class TestPdfs:
    """PDF pages selected by the page strategy: text layer passes, scans are measured, the file is never changed."""

    def test_born_digital_pdf_is_measured_and_passes(self, gate):
        data = text_pdf()
        result = gate.check(data, "application/pdf", "invoice")

        assert result.status == "ok"
        assert result.data == data
        assert result.metrics["pages"][0]["sharpness_p90"] > 1.0

    def test_text_layer_does_not_save_a_blurry_scan(self, gate):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(scanned_pdf(text_page(blur=6)))))
        ocr = PdfReader(BytesIO(text_pdf(invisible=True))).pages[0]
        writer.pages[0].merge_page(ocr)
        out = BytesIO()
        writer.write(out)

        data = out.getvalue()
        with pdfium.PdfDocument(data) as document:
            assert len(document[0].get_textpage().get_text_bounded().strip()) > 100

        result = gate.check(data, "application/pdf", "invoice")

        assert result.reasons == ["blurry"]

    def test_sharp_scan_passes_unchanged(self, gate):
        data = scanned_pdf(text_page())
        result = gate.check(data, "application/pdf", "invoice")

        assert result.status == "ok"
        assert result.data == data
        assert result.mime_type == ""
        assert result.metrics["pages"][0]["page"] == 0

    def test_blurry_scan_is_rejected(self, gate):
        result = gate.check(scanned_pdf(text_page(blur=6)), "application/pdf", "invoice")

        assert result.reasons == ["blurry"]

    def test_only_the_pages_of_the_strategy_are_checked(self, gate):
        data = scanned_pdf(text_page(), text_page(), Image.new("RGB", (1200, 1600), "white"))
        result = gate.check(data, "application/pdf", "insurance_policy")

        assert result.status == "ok"
        assert [page["page"] for page in result.metrics["pages"]] == [0, 1]

    def test_stops_at_the_first_rejected_page(self, gate):
        blank = Image.new("RGB", (1200, 1600), "white")
        result = gate.check(scanned_pdf(blank, text_page(blur=6)), "application/pdf", "ine")

        assert result.reasons == ["document_not_found"]
        assert len(result.metrics["pages"]) == 1

    def test_pdf_over_the_page_limit_is_unreadable(self, gate):
        blank = Image.new("RGB", (200, 200), "white")
        result = gate.check(scanned_pdf(*[blank] * 6), "application/pdf", "ine")

        assert result.reasons == ["unreadable"]
        assert result.metrics["error"] == "InputTooLargeError"

    def test_password_protected_pdf_is_unreadable(self, gate):
        writer = PdfWriter(clone_from=PdfReader(BytesIO(text_pdf())))
        writer.encrypt("secret")
        out = BytesIO()
        writer.write(out)

        result = gate.check(out.getvalue(), "application/pdf", "invoice")

        assert result.reasons == ["unreadable"]
        assert result.metrics["error"] == "ExtractionError"

    def test_corrupt_pdf_is_unreadable(self, gate):
        result = gate.check(b"%PDF-1.7 broken", "application/pdf", "invoice")

        assert result.reasons == ["unreadable"]

    def test_huge_page_is_rendered_under_the_pixel_cap(self, gate):
        page = text_page().resize((6000, 8000))
        with patch("app.documents.quality.pdf.QualityConfig.PDF_RENDER_MAX_PIXELS", 4_000_000):
            result = gate.check(scanned_pdf(page), "application/pdf", "invoice")

        rendered = result.metrics["pages"][0]
        assert rendered["width"] * rendered["height"] <= 4_000_000 * 1.01


class TestSharedGate:
    """The dependency returns one shared gate."""

    def test_get_quality_gate_is_cached(self):
        assert get_quality_gate() is get_quality_gate()
        assert isinstance(get_quality_gate(), DocumentQualityGate)

    def test_result_status(self):
        assert QualityResult(data=b"x").status == "ok"
        assert QualityResult(data=b"x", reasons=["blurry"]).status == "rejected"
