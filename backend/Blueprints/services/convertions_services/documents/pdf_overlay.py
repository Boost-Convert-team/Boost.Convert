import pymupdf


FONT_NAME = "BoostSans"
FONT = pymupdf.Font("helv")


def add_overlay(page: pymupdf.Page, overlay: pymupdf.Document, overlay_to_visible: pymupdf.Matrix) -> int:
    overlay_height = overlay[0].rect.height
    page.show_pdf_page(page.rect, overlay, 0)

    overlay_to_page = (
        pymupdf.Matrix(1, 0, 0, -1, 0, overlay_height)
        * overlay_to_visible
        * get_visible_to_pdf_matrix(page)
    )
    newest_form_xref = max(form[0] for form in page.get_xobjects())
    page.parent.xref_set_key(newest_form_xref, "Matrix", format_matrix(overlay_to_page))

    return newest_form_xref


def repeat_overlay(page: pymupdf.Page, form_xref: int) -> None:
    document = page.parent
    form_name = f"BoostOverlay{form_xref}"
    resources_xref = get_own_resources_xref(page)
    drawing_xref = document.get_new_xref()

    page.wrap_contents()
    add_resource(document, resources_xref, "XObject", form_name, form_xref)
    document.update_object(drawing_xref, "<<>>")
    document.update_stream(drawing_xref, f"q /{form_name} Do Q".encode())
    contents = " ".join(f"{xref} 0 R" for xref in [*page.get_contents(), drawing_xref])
    document.xref_set_key(page.xref, "Contents", f"[{contents}]")


def add_resource(
    document: pymupdf.Document,
    resources_xref: int,
    category: str,
    name: str,
    resource_xref: int,
) -> None:
    category_type, category_value = document.xref_get_key(resources_xref, category)
    reference = f"{resource_xref} 0 R"

    if category_type == "xref":
        document.xref_set_key(int(category_value.split()[0]), name, reference)
        return

    document.xref_set_key(resources_xref, f"{category}/{name}", reference)


def get_own_resources_xref(page: pymupdf.Page) -> int:
    document = page.parent
    owner_xref = page.xref

    while document.xref_get_key(owner_xref, "Resources")[0] == "null":
        parent_type, parent = document.xref_get_key(owner_xref, "Parent")

        if parent_type != "xref":
            break

        owner_xref = int(parent.split()[0])

    value_type, value = document.xref_get_key(owner_xref, "Resources")

    if value_type == "xref":
        document.xref_set_key(page.xref, "Resources", value)
        return int(value.split()[0])

    resources_xref = document.get_new_xref()
    document.update_object(resources_xref, value if value_type == "dict" else "<<>>")
    document.xref_set_key(page.xref, "Resources", f"{resources_xref} 0 R")

    return resources_xref


# O transformation_matrix do PyMuPDF ignora a rotação; este cálculo inclui rotação, corte e UserUnit.
def get_visible_to_pdf_matrix(page: pymupdf.Page) -> pymupdf.Matrix:
    pdf_to_visible = pymupdf.mupdf.FzMatrix()
    pdf_page = pymupdf.mupdf.pdf_page_from_fz_page(page.this)
    pymupdf.mupdf.pdf_page_transform(pdf_page, pymupdf.mupdf.FzRect(), pdf_to_visible)

    return ~pymupdf.Matrix(
        pdf_to_visible.a,
        pdf_to_visible.b,
        pdf_to_visible.c,
        pdf_to_visible.d,
        pdf_to_visible.e,
        pdf_to_visible.f,
    )


def format_matrix(matrix: pymupdf.Matrix) -> str:
    return "[" + " ".join(f"{value:.6f}" for value in matrix) + "]"


def create_text_overlay(size: tuple[float, float]) -> pymupdf.Document:
    overlay = pymupdf.open()
    page = overlay.new_page(width=size[0], height=size[1])
    page.insert_font(fontname=FONT_NAME, fontbuffer=FONT.buffer)

    return overlay


def ensure_writable_text(text: str) -> None:
    unknown = sorted({character for character in text if is_unknown_character(character)})

    if unknown:
        raise ValueError(f"Estes caracteres não podem ser escritos no PDF: {' '.join(unknown[:10])}")


def is_unknown_character(character: str) -> bool:
    return not character.isspace() and not FONT.has_glyph(ord(character))
