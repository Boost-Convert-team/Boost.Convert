from dataclasses import dataclass


@dataclass(frozen=True)
class NameWords:
    tool_suffixes: dict[str, str]
    more_files: str
    part: str
    page: str
    image: str
    sheet: str
    table: str
    text: str
    page_label: str


TOOL_SUFFIXES: dict[str, str] = {
    "image_compress": "comprimida",
    "image_resize": "redimensionada",
    "pdf_compress": "comprimido",
    "pdf_compress_target": "comprimido",
    "pdf_court_filing": "tribunal",
    "pdf_edit": "editado",
    "pdf_extract_images": "imagens",
    "pdf_extract_pages": "paginas_extraidas",
    "pdf_merge": "unido",
    "pdf_number_pages": "numerado",
    "pdf_ocr": "pesquisavel",
    "pdf_organize": "reordenado",
    "pdf_protect": "protegido",
    "pdf_redact": "tarjado",
    "pdf_remove_pages": "paginas_removidas",
    "pdf_rotate": "rotacionado",
    "pdf_sign": "assinado",
    "pdf_split": "dividido",
    "pdf_split_size": "dividido",
    "pdf_to_jpg": "paginas_jpg",
    "pdf_to_pdfa": "pdfa",
    "pdf_to_png": "paginas_png",
    "pdf_unlock": "desbloqueado",
    "pdf_watermark": "com_marca_dagua",
    "saved_routine": "pronto",
}

ENGLISH_TOOL_SUFFIXES: dict[str, str] = {
    "image_compress": "compressed",
    "image_resize": "resized",
    "pdf_compress": "compressed",
    "pdf_compress_target": "compressed",
    "pdf_court_filing": "court",
    "pdf_edit": "edited",
    "pdf_extract_images": "images",
    "pdf_extract_pages": "pages_extracted",
    "pdf_merge": "merged",
    "pdf_number_pages": "numbered",
    "pdf_ocr": "searchable",
    "pdf_organize": "reordered",
    "pdf_protect": "protected",
    "pdf_redact": "redacted",
    "pdf_remove_pages": "pages_removed",
    "pdf_rotate": "rotated",
    "pdf_sign": "signed",
    "pdf_split": "split",
    "pdf_split_size": "split",
    "pdf_to_jpg": "pages_jpg",
    "pdf_to_pdfa": "pdfa",
    "pdf_to_png": "pages_png",
    "pdf_unlock": "unlocked",
    "pdf_watermark": "watermarked",
    "saved_routine": "ready",
}

SPANISH_TOOL_SUFFIXES: dict[str, str] = {
    "image_compress": "comprimida",
    "image_resize": "redimensionada",
    "pdf_compress": "comprimido",
    "pdf_compress_target": "comprimido",
    "pdf_court_filing": "tribunal",
    "pdf_edit": "editado",
    "pdf_extract_images": "imagenes",
    "pdf_extract_pages": "paginas_extraidas",
    "pdf_merge": "unido",
    "pdf_number_pages": "numerado",
    "pdf_ocr": "buscable",
    "pdf_organize": "reordenado",
    "pdf_protect": "protegido",
    "pdf_redact": "censurado",
    "pdf_remove_pages": "paginas_eliminadas",
    "pdf_rotate": "rotado",
    "pdf_sign": "firmado",
    "pdf_split": "dividido",
    "pdf_split_size": "dividido",
    "pdf_to_jpg": "paginas_jpg",
    "pdf_to_pdfa": "pdfa",
    "pdf_to_png": "paginas_png",
    "pdf_unlock": "desbloqueado",
    "pdf_watermark": "con_marca_de_agua",
    "saved_routine": "listo",
}

PORTUGUESE_WORDS = NameWords(
    tool_suffixes=TOOL_SUFFIXES,
    more_files="e_mais_{count}",
    part="parte",
    page="pagina",
    image="imagem",
    sheet="Planilha",
    table="Tabela",
    text="Texto",
    page_label="pág.",
)

ENGLISH_WORDS = NameWords(
    tool_suffixes=ENGLISH_TOOL_SUFFIXES,
    more_files="and_{count}_more",
    part="part",
    page="page",
    image="image",
    sheet="Sheet",
    table="Table",
    text="Text",
    page_label="p.",
)

SPANISH_WORDS = NameWords(
    tool_suffixes=SPANISH_TOOL_SUFFIXES,
    more_files="y_{count}_mas",
    part="parte",
    page="pagina",
    image="imagen",
    sheet="Hoja",
    table="Tabla",
    text="Texto",
    page_label="pág.",
)

WORDS_BY_LANGUAGE = {
    "pt": PORTUGUESE_WORDS,
    "en": ENGLISH_WORDS,
    "es": SPANISH_WORDS,
}
