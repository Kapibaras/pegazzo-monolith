from io import BytesIO

from PIL import Image, ImageOps

from app.config.constants import QualityConfig


class UnreadableFileError(Exception):
    """The file cannot be decoded or is over the pixel cap."""


def decode(data: bytes) -> tuple[Image.Image, bool]:
    """Decode an image with its EXIF orientation applied, as RGB on white; return it and whether EXIF rotated it.

    The pixel cap is read from the header before decoding. Large JPEGs are decoded with draft mode (a 1/2, 1/4 or 1/8
    scale that keeps the long side at least ``JPEG_DRAFT_LONG_SIDE``).
    """
    image = Image.open(BytesIO(data))
    cap = QualityConfig.MAX_PIXELS.get(image.format or "")
    if cap is None or image.width * image.height > cap:
        msg = f"Unsupported image format or over the pixel cap: {image.format}"
        raise UnreadableFileError(msg)
    if image.format == "JPEG":
        scale = QualityConfig.JPEG_DRAFT_LONG_SIDE / max(image.size)
        image.draft("RGB", (round(image.width * scale), round(image.height * scale)))
    try:
        image.load()
        rotated = image.getexif().get(0x0112, 1) in range(2, 9)
        image = ImageOps.exif_transpose(image)
        return to_rgb(image), rotated
    except ValueError as ex:
        msg = "The image cannot be decoded"
        raise UnreadableFileError(msg) from ex


def to_rgb(image: Image.Image) -> Image.Image:
    """Return *image* as RGB; transparent areas become white and other modes (CMYK, 16-bit, palette) are converted."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if image.mode.startswith(("I", "F")):
        image = image.point(lambda value: value / 256).convert("L")
    return image.convert("RGB")


def encode_jpeg(image: Image.Image) -> bytes:
    """Encode *image* as JPEG with its long side capped at the output size."""
    longest = max(image.size)
    if longest > QualityConfig.OUTPUT_LONG_SIDE:
        scale = QualityConfig.OUTPUT_LONG_SIDE / longest
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    out = BytesIO()
    image.save(out, format="JPEG", quality=QualityConfig.OUTPUT_JPEG_QUALITY)
    return out.getvalue()
