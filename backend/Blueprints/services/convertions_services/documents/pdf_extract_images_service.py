import hashlib
import zipfile

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import open_pdf
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process
from Blueprints.services.convertions_services.naming.output_names import (
    get_page_image_filename,
    read_document_name,
    read_name_words,
)


COMMON_IMAGE_EXTENSIONS = {"jpeg", "jpg", "png"}
MAX_IMAGE_PIXELS = 100_000_000


@in_own_process()
def convert_pdf_extract_images(input_path, output_path, options=None):
    document_name = read_document_name(options)
    words = read_name_words(options)
    seen_xrefs = set()
    seen_digests = set()

    with open_pdf(input_path) as document:
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as archive:
            for page_number, page in enumerate(document, start=1):
                images = page.get_images(full=True)

                for image_number, image_info in enumerate(images, start=1):
                    xref, mask_xref, width, height = image_info[:4]

                    if xref in seen_xrefs or width * height > MAX_IMAGE_PIXELS:
                        continue

                    seen_xrefs.add(xref)
                    image = read_image(document, xref, mask_xref)

                    if image is None:
                        continue

                    extension, content = image
                    digest = hashlib.sha256(content).digest()

                    if digest in seen_digests:
                        continue

                    seen_digests.add(digest)
                    filename = get_page_image_filename(
                        document_name,
                        page_number,
                        document.page_count,
                        image_number,
                        len(images),
                        extension,
                        words,
                    )
                    archive.writestr(filename, content)

    if not seen_digests:
        raise ValueError("Nao encontrei imagens incorporadas neste PDF.")


def read_image(document: pymupdf.Document, xref: int, mask_xref: int) -> tuple[str, bytes] | None:
    try:
        if mask_xref:
            return "png", read_transparent_png(document, xref, mask_xref)

        image = document.extract_image(xref)

        if image and image["ext"] in COMMON_IMAGE_EXTENSIONS:
            return image["ext"].replace("jpeg", "jpg"), image["image"]

        return "png", read_png(document, xref)
    except (RuntimeError, ValueError):
        return None


def read_transparent_png(document: pymupdf.Document, xref: int, mask_xref: int) -> bytes:
    picture = pymupdf.Pixmap(document, xref)
    mask = pymupdf.Pixmap(document, mask_xref)

    if picture.alpha:
        picture = pymupdf.Pixmap(picture, 0)

    if (picture.width, picture.height) != (mask.width, mask.height):
        mask = pymupdf.Pixmap(mask, picture.width, picture.height, None)

    if picture.colorspace is None or picture.colorspace.n > 3:
        picture = pymupdf.Pixmap(pymupdf.csRGB, picture)

    return pymupdf.Pixmap(picture, mask).tobytes("png")


def read_png(document: pymupdf.Document, xref: int) -> bytes:
    picture = pymupdf.Pixmap(document, xref)

    if picture.colorspace is not None and picture.colorspace.n > 3:
        picture = pymupdf.Pixmap(pymupdf.csRGB, picture)

    return picture.tobytes("png")
