from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def text_page(size=(1200, 1600), background=255, ink=0, blur=0.0) -> Image.Image:
    image = Image.new("L", size, background)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=28)
    for line in range((size[1] - 120) // 37):
        draw.text((60, 60 + line * 37), f"Linea {line:02d} CONCEPTO IMPORTE 1234.56 FOLIO ABC", fill=ink, font=font)
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    return image.convert("RGB")


def encode(image: Image.Image, image_format: str = "JPEG", **options) -> bytes:
    out = BytesIO()
    image.save(out, format=image_format, **options)
    return out.getvalue()


def scanned_pdf(*pages: Image.Image) -> bytes:
    out = BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=list(pages[1:]), resolution=150)
    return out.getvalue()


def text_pdf(pages: int = 1, *, invisible: bool = False) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        },
    )
    for _ in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})},
        )
        mode = 3 if invisible else 0
        lines = "".join(
            f"BT /F1 12 Tf {mode} Tr 72 {720 - i * 16} Td (Factura folio A{i:03d} importe 1234.56) Tj ET " for i in range(20)
        )
        content = DecodedStreamObject()
        content.set_data(lines.encode())
        page.replace_contents(content)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()
