import threading
from collections.abc import Iterator
from dataclasses import dataclass

import pypdfium2 as pdfium
from PIL import Image

from app.config.constants import QualityConfig
from app.documents.extraction.pages import page_strategy, read_pdf, select_pages
from app.documents.registry import get_max_pages

_PDFIUM_LOCK = threading.Lock()


@dataclass(frozen=True)
class PdfPage:
    """One page selected by the page strategy: its index and its render."""

    index: int
    image: Image.Image


def selected_pages(data: bytes, declared_type: str) -> Iterator[PdfPage]:
    """Yield the rendered pages of a PDF that its document type sends to the model.

    The page limit of the type is checked first from the declared page count (a hostile page tree is not walked).
    Every page is rendered, with or without a text layer, at ``PDF_DPI``, scaled down when the render would exceed
    ``PDF_RENDER_MAX_PIXELS``.
    """
    reader = read_pdf(data, get_max_pages(declared_type))
    keep = select_pages(len(reader.pages), page_strategy(declared_type))
    with _PDFIUM_LOCK:
        document = pdfium.PdfDocument(data)
    try:
        for index in keep:
            with _PDFIUM_LOCK:
                page = _page(document, index)
            yield page
    finally:
        with _PDFIUM_LOCK:
            document.close()


def _page(document: pdfium.PdfDocument, index: int) -> PdfPage:
    page = document[index]
    try:
        width, height = page.get_size()
        scale = QualityConfig.PDF_DPI / 72
        pixels = width * height * scale * scale
        if pixels > QualityConfig.PDF_RENDER_MAX_PIXELS:
            scale *= (QualityConfig.PDF_RENDER_MAX_PIXELS / pixels) ** 0.5
        bitmap = page.render(scale=scale)
        try:
            return PdfPage(index, image=bitmap.to_pil().convert("RGB"))
        finally:
            bitmap.close()
    finally:
        page.close()
