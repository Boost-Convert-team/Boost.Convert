import base64
import binascii
import io

import pymupdf
from PIL import Image

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_overlay import add_overlay
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


PNG_DATA_URL_PREFIX = "data:image/png;base64,"
MAX_DATA_URL_CHARACTERS = 400_000
MAX_SIGNATURE_PIXELS = 4_000_000
POSITION_SCALE = 1000
MIN_SIGNATURE_WIDTH = 20
DEFAULT_X = "350"
DEFAULT_Y = "780"
DEFAULT_WIDTH = "300"
MISSING_SIGNATURE_MESSAGE = "Desenhe ou envie a imagem da sua assinatura antes de continuar."
INVALID_SIGNATURE_MESSAGE = "Não foi possível ler a imagem da assinatura. Desenhe de novo ou envie outra imagem."


@in_own_process()
def convert_pdf_sign(input_path, output_path, options=None):
    options = options or {}
    signature = read_signature_image(options.get("signature_image"))
    page_number = read_integer(options, "signature_page", "1")
    x = read_position(options, "signature_x", DEFAULT_X)
    y = read_position(options, "signature_y", DEFAULT_Y)
    width = read_position(options, "signature_width", DEFAULT_WIDTH)

    with open_pdf(input_path) as document:
        ensure_page_exists(page_number, document.page_count)
        page = document[page_number - 1]
        signature_rect = place_signature(page.rect, signature.size, x, y, width)
        stamp_signature(page, signature, signature_rect)
        document.save(output_path, garbage=choose_garbage_level(document), deflate=True)


def read_signature_image(data_url: str | None) -> Image.Image:
    signature = decode_png(read_png_bytes(str(data_url or "").strip()))

    if is_blank(signature):
        raise ValueError("A imagem da assinatura está em branco. Desenhe ou envie a assinatura de novo.")

    return signature


def read_png_bytes(data_url: str) -> bytes:
    if not data_url:
        raise ValueError(MISSING_SIGNATURE_MESSAGE)

    if len(data_url) > MAX_DATA_URL_CHARACTERS:
        raise ValueError("A imagem da assinatura é grande demais. Envie uma imagem menor.")

    if not data_url.startswith(PNG_DATA_URL_PREFIX):
        raise ValueError(INVALID_SIGNATURE_MESSAGE)

    try:
        return base64.b64decode(data_url.removeprefix(PNG_DATA_URL_PREFIX), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(INVALID_SIGNATURE_MESSAGE) from exc


def decode_png(png_bytes: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(png_bytes), formats=("PNG",))
    except Exception as exc:
        raise ValueError(INVALID_SIGNATURE_MESSAGE) from exc

    if image.width * image.height > MAX_SIGNATURE_PIXELS:
        raise ValueError("A imagem da assinatura tem dimensões grandes demais. Envie uma imagem menor.")

    try:
        return image.convert("RGBA")
    except Exception as exc:
        raise ValueError(INVALID_SIGNATURE_MESSAGE) from exc


def is_blank(image: Image.Image) -> bool:
    has_single_color = image.getcolors(maxcolors=1) is not None
    is_transparent = image.getchannel("A").getextrema()[1] == 0

    return has_single_color or is_transparent


def read_position(options: dict, name: str, default: str) -> int:
    return min(max(read_integer(options, name, default), 0), POSITION_SCALE)


def read_integer(options: dict, name: str, default: str) -> int:
    try:
        return int(options.get(name) or default)
    except (TypeError, ValueError) as exc:
        raise ValueError("A posição da assinatura é inválida. Posicione a assinatura na página de novo.") from exc


def ensure_page_exists(page_number: int, page_count: int) -> None:
    if 1 <= page_number <= page_count:
        return

    raise ValueError(f"A página {page_number} não existe neste PDF, que vai até a página {page_count}. Escolha outra.")


def place_signature(
    page_rect: pymupdf.Rect,
    image_size: tuple[int, int],
    x: int,
    y: int,
    width: int,
) -> pymupdf.Rect:
    height_ratio = image_size[1] / image_size[0]
    wanted_width = page_rect.width * max(width, MIN_SIGNATURE_WIDTH) / POSITION_SCALE
    signature_width = min(wanted_width, page_rect.height / height_ratio)
    signature_height = signature_width * height_ratio
    left = min(page_rect.width * x / POSITION_SCALE, page_rect.width - signature_width)
    top = min(page_rect.height * y / POSITION_SCALE, page_rect.height - signature_height)

    return pymupdf.Rect(left, top, left + signature_width, top + signature_height)


def stamp_signature(page: pymupdf.Page, signature: Image.Image, signature_rect: pymupdf.Rect) -> None:
    png = io.BytesIO()
    signature.save(png, format="PNG")

    with pymupdf.open() as overlay:
        overlay_page = overlay.new_page(width=page.rect.width, height=page.rect.height)
        overlay_page.insert_image(signature_rect, stream=png.getvalue())
        add_overlay(page, overlay, pymupdf.Identity)
