from i18n.messages import localize
from i18n.request_language import current_language

Option = dict[str, object]
Choice = dict[str, str]

DEFAULT_TEXT_LENGTH = 500
PAGE_LIST_LENGTH = 5000
SIGNATURE_IMAGE_LENGTH = 400_001
REQUIRED_OPTIONS = frozenset(
    {
        "edit_text",
        "max_size_mb",
        "page_order",
        "pages_to_delete",
        "pages_to_extract",
        "pdf_password",
        "target_size_mb",
        "watermark_text",
    }
)


def choice(value: str, label: str, language: str | None = None) -> Choice:
    if language is None:
        return {"value": value, "label": label}

    return {"value": value, "label": label, "language": language}


def select_option(
    name: str,
    label: str,
    default: str,
    choices: list[Choice],
) -> Option:
    return {
        "name": name,
        "label": label,
        "type": "select",
        "default": default,
        "choices": choices,
    }


AUDIO_BITRATE_OPTION = select_option(
    "audio_bitrate",
    "Qualidade do MP3",
    "320k",
    [
        choice("128k", "128 kbps"),
        choice("192k", "192 kbps"),
        choice("256k", "256 kbps"),
        choice("320k", "320 kbps"),
    ],
)
AUDIO_SAMPLE_RATE_OPTION = select_option(
    "sample_rate",
    "Taxa de amostragem",
    "original",
    [
        choice("original", "Original"),
        choice("44100", "44.1 kHz"),
        choice("48000", "48 kHz"),
    ],
)
IMAGE_QUALITY_OPTION = select_option(
    "image_quality",
    "Qualidade do JPEG",
    "95",
    [
        choice("70", "Menor arquivo"),
        choice("85", "Equilibrada"),
        choice("95", "Alta qualidade"),
    ],
)
GIF_FPS_OPTION = select_option(
    "gif_fps",
    "Frames por segundo",
    "10",
    [
        choice("original", "Original"),
        choice("10", "10 fps"),
        choice("15", "15 fps"),
        choice("24", "24 fps"),
    ],
)
GIF_WIDTH_OPTION = select_option(
    "gif_width",
    "Largura do GIF",
    "480",
    [
        choice("original", "Original"),
        choice("480", "480 px"),
        choice("720", "720 px"),
        choice("1080", "1080 px"),
    ],
)
GIF_DURATION_OPTION = select_option(
    "gif_duration",
    "Duração do GIF",
    "10",
    [
        choice("5", "5 segundos"),
        choice("10", "10 segundos"),
        choice("15", "15 segundos"),
        choice("original", "Original"),
    ],
)
VIDEO_QUALITY_OPTION = select_option(
    "video_quality",
    "Qualidade do vídeo",
    "high",
    [
        choice("smaller", "Menor arquivo"),
        choice("balanced", "Equilibrada"),
        choice("high", "Alta qualidade"),
    ],
)
WEBM_QUALITY_OPTION = select_option(
    "video_quality",
    "Qualidade do vídeo",
    "balanced",
    [
        choice("smaller", "Menor arquivo"),
        choice("balanced", "Equilibrada"),
        choice("high", "Alta qualidade"),
    ],
)
PDF_COMPRESSION_OPTION = select_option(
    "compression_level",
    "Nível de compressão",
    "balanced",
    [
        choice("light", "Leve"),
        choice("balanced", "Equilibrada"),
        choice("strong", "Forte"),
    ],
)
PDF_ROTATION_OPTION = select_option(
    "rotation_angle",
    "Rotação",
    "90",
    [
        choice("90", "90 graus"),
        choice("180", "180 graus"),
        choice("270", "270 graus"),
    ],
)

PDF_PAGE_RANGES_OPTION: Option = {
    "name": "page_ranges",
    "label": "Páginas ou intervalos",
    "type": "text",
    "default": "",
    "placeholder": "Ex: 1-3,5,8-10. Vazio vale para todas as páginas.",
    "max_length": PAGE_LIST_LENGTH,
}
PDF_PASSWORD_OPTION: Option = {
    "name": "pdf_password",
    "label": "Senha do PDF",
    "type": "password",
    "default": "",
    "placeholder": "Senha",
}
PDF_EDIT_TEXT_OPTION: Option = {
    "name": "edit_text",
    "label": "Texto para adicionar",
    "type": "text",
    "default": "",
    "placeholder": "Texto que será inserido no PDF",
}
PDF_EDIT_PAGE_OPTION: Option = {
    "name": "edit_page",
    "label": "Página",
    "type": "number",
    "default": "1",
    "min": "1",
    "step": "1",
}
PDF_EDIT_X_OPTION: Option = {
    "name": "x_position",
    "label": "Posição X",
    "type": "number",
    "default": "72",
    "min": "0",
    "step": "1",
}
PDF_EDIT_Y_OPTION: Option = {
    "name": "y_position",
    "label": "Posição Y",
    "type": "number",
    "default": "72",
    "min": "0",
    "step": "1",
}
PDF_EDIT_FONT_SIZE_OPTION: Option = {
    "name": "font_size",
    "label": "Tamanho da fonte",
    "type": "number",
    "default": "14",
    "min": "6",
    "max": "72",
    "step": "1",
}

PDF_PAGE_ORDER_OPTION: Option = {
    "name": "page_order",
    "label": "Nova ordem das páginas",
    "type": "text",
    "default": "",
    "placeholder": "Ex: 3,1,2. Páginas fora da lista vêm depois, na ordem original.",
    "max_length": PAGE_LIST_LENGTH,
}
PDF_PAGES_TO_DELETE_OPTION: Option = {
    "name": "pages_to_delete",
    "label": "Páginas para remover",
    "type": "text",
    "default": "",
    "placeholder": "Ex: 2 ou 4-6,9",
    "max_length": PAGE_LIST_LENGTH,
}
PDF_PAGES_TO_EXTRACT_OPTION: Option = {
    "name": "pages_to_extract",
    "label": "Páginas para extrair",
    "type": "text",
    "default": "",
    "placeholder": "Ex: 2 ou 4-6,9",
    "max_length": PAGE_LIST_LENGTH,
}
PDF_MAX_SIZE_OPTION: Option = {
    "name": "max_size_mb",
    "label": "Tamanho máximo de cada parte (MB)",
    "type": "text",
    "default": "5",
    "placeholder": "Ex: 5 ou 1,5",
}
PDF_TARGET_SIZE_OPTION: Option = {
    "name": "target_size_mb",
    "label": "Tamanho máximo do PDF (MB)",
    "type": "text",
    "default": "5",
    "placeholder": "Ex: 5 ou 1,5",
}
PDF_NUMBER_FORMAT_OPTION = select_option(
    "number_format",
    "Formato do número",
    "plain",
    [
        choice("plain", "1"),
        choice("of_total", "1 de 10"),
        choice("of_total_en", "1 of 10", "en"),
        choice("page", "Página 1"),
        choice("page_en", "Page 1", "en"),
        choice("sheet", "Fls. 1"),
    ],
)
PDF_NUMBER_POSITION_OPTION = select_option(
    "number_position",
    "Posição na página",
    "bottom-right",
    [
        choice("bottom-right", "Embaixo, à direita"),
        choice("bottom-center", "Embaixo, no centro"),
        choice("bottom-left", "Embaixo, à esquerda"),
        choice("top-right", "Em cima, à direita"),
        choice("top-center", "Em cima, no centro"),
        choice("top-left", "Em cima, à esquerda"),
    ],
)
PDF_NUMBER_START_OPTION: Option = {
    "name": "number_start",
    "label": "Começar do número",
    "type": "number",
    "default": "1",
    "min": "1",
    "max": "99999",
    "step": "1",
}
PDF_REDACT_TERMS_OPTION: Option = {
    "name": "redact_terms",
    "label": "O que você quer esconder? (separe com ponto e vírgula)",
    "type": "text",
    "default": "",
    "placeholder": "Ex: Maria da Silva; Rua das Flores, 10",
    "max_length": 2000,
}
PDF_REDACT_PATTERNS_OPTION = select_option(
    "redact_patterns",
    "Esconder automaticamente",
    "cpf_cnpj",
    [
        choice("cpf_cnpj", "CPF e CNPJ"),
        choice("all", "CPF, CNPJ, e-mail, telefone e CEP"),
        choice("none", "Só as palavras que eu digitar"),
    ],
)
PDFA_LEVEL_OPTION = select_option(
    "pdfa_level",
    "Versão do PDF/A",
    "2b",
    [
        choice("2b", "PDF/A-2b (recomendado)"),
        choice("1b", "PDF/A-1b (só se pedirem)"),
    ],
)
SIGNATURE_IMAGE_OPTION: Option = {
    "name": "signature_image",
    "label": "Assinatura",
    "type": "signature",
    "default": "",
}
SIGNATURE_PAGE_OPTION: Option = {
    "name": "signature_page",
    "label": "Página da assinatura",
    "type": "number",
    "default": "1",
    "min": "1",
}


def signature_position_option(name: str, label: str, default: str) -> Option:
    return {
        "name": name,
        "label": label,
        "type": "number",
        "default": default,
        "min": "0",
        "max": "1000",
    }


SIGNATURE_OPTIONS = (
    SIGNATURE_IMAGE_OPTION,
    SIGNATURE_PAGE_OPTION,
    signature_position_option("signature_x", "Posição horizontal", "350"),
    signature_position_option("signature_y", "Posição vertical", "780"),
    signature_position_option("signature_width", "Largura", "300"),
)
WATERMARK_TEXT_OPTION: Option = {
    "name": "watermark_text",
    "label": "Texto da marca d'água",
    "type": "text",
    "default": "",
    "placeholder": "Ex: CONFIDENCIAL",
}
WATERMARK_OPACITY_OPTION = select_option(
    "watermark_opacity",
    "Opacidade",
    "0.3",
    [
        choice("0.15", "Suave"),
        choice("0.3", "Média"),
        choice("0.5", "Forte"),
    ],
)
WATERMARK_POSITION_OPTION = select_option(
    "watermark_position",
    "Posição",
    "diagonal",
    [
        choice("diagonal", "Diagonal"),
        choice("center", "Centro"),
        choice("top", "Topo"),
        choice("bottom", "Rodapé"),
    ],
)
IMAGE_COMPRESSION_OPTION = select_option(
    "compression_level",
    "Nível de compressão",
    "balanced",
    [
        choice("light", "Leve (mais qualidade)"),
        choice("balanced", "Equilibrada"),
        choice("strong", "Forte (menor arquivo)"),
    ],
)
IMAGE_RESIZE_MODE_OPTION = select_option(
    "resize_mode",
    "Redimensionar por",
    "percent",
    [
        choice("percent", "Porcentagem"),
        choice("dimensions", "Largura e altura"),
    ],
)
IMAGE_RESIZE_PERCENT_OPTION: Option = {
    "name": "resize_percent",
    "label": "Porcentagem do tamanho original",
    "type": "number",
    "default": "50",
    "min": "1",
    "max": "400",
    "step": "1",
}
IMAGE_RESIZE_WIDTH_OPTION: Option = {
    "name": "resize_width",
    "label": "Largura em px (0 = automática)",
    "type": "number",
    "default": "0",
    "min": "0",
    "max": "10000",
    "step": "1",
}
IMAGE_RESIZE_HEIGHT_OPTION: Option = {
    "name": "resize_height",
    "label": "Altura em px (0 = automática)",
    "type": "number",
    "default": "0",
    "min": "0",
    "max": "10000",
    "step": "1",
}
OCR_LANGUAGE_OPTION = select_option(
    "ocr_language",
    "Idioma do texto",
    "por+eng",
    [
        choice("por+eng", "Português e inglês"),
        choice("por", "Português"),
        choice("eng", "Inglês"),
    ],
)
COURT_MAX_SIZE_OPTION: Option = {
    "name": "max_size_mb",
    "label": "Limite de cada arquivo no tribunal (MB)",
    "type": "text",
    "default": "5",
    "placeholder": "Ex: 5 ou 1,5. O limite aparece na tela de envio do tribunal.",
}
COURT_OCR_OPTION = select_option(
    "court_ocr",
    "Reconhecer o texto das páginas escaneadas",
    "yes",
    [
        choice("yes", "Sim, deixar pesquisável"),
        choice("no", "Não"),
    ],
)
COURT_PDFA_OPTION = select_option(
    "court_pdfa",
    "Formato dos arquivos",
    "yes",
    [
        choice("yes", "PDF/A (recomendado)"),
        choice("no", "PDF comum"),
    ],
)
COURT_NUMBERING_OPTION = select_option(
    "court_numbering",
    "Numerar as folhas em sequência",
    "no",
    [
        choice("no", "Não numerar"),
        choice("yes", "Sim: Fls. 1, 2, 3..."),
    ],
)
CSV_SEPARATOR_OPTION: Option = {
    **select_option(
        "csv_separator",
        "Separador das colunas",
        "semicolon",
        [
            choice("semicolon", "Ponto e vírgula (Excel)"),
            choice("comma", "Vírgula (outros programas)"),
        ],
    ),
    "language_defaults": {"en": "comma"},
}

MP3_ROUTES = {
    "/convert/aac-to-mp3",
    "/convert/flac-to-mp3",
    "/convert/ogg-to-mp3",
    "/convert/wav-to-mp3",
    "/convert/wma-to-mp3",
    "/convert/mp4-to-mp3",
}
WAV_ROUTES = {
    "/convert/flac-to-wav",
    "/convert/mp3-to-wav",
    "/convert/ogg-to-wav",
    "/convert/mp4-to-wav",
}
JPG_ROUTES = {
    "/convert/heic-to-jpg",
    "/convert/png-to-jpg",
    "/convert/svg-to-jpg",
    "/convert/webp-to-jpg",
}
VIDEO_ROUTES = {
    "/convert/avi-to-mp4",
    "/convert/mkv-to-mp4",
    "/convert/mov-to-mp4",
    "/convert/mp4-to-mkv",
    "/convert/mp4-to-mov",
    "/convert/mp4-to-webm",
    "/convert/webm-to-mp4",
}

CSV_ROUTES = {
    "/convert/json-to-csv",
    "/convert/pdf-to-csv",
    "/convert/xlsx-to-csv",
}
OCR_ROUTES = {
    "/convert/pdf-ocr",
    "/convert/pdf-ocr-docx",
    "/convert/pdf-ocr-txt",
}

CONVERSION_OPTIONS_BY_ROUTE = {
    **{route: (AUDIO_BITRATE_OPTION,) for route in MP3_ROUTES},
    **{route: (AUDIO_SAMPLE_RATE_OPTION,) for route in WAV_ROUTES},
    **{route: (IMAGE_QUALITY_OPTION,) for route in JPG_ROUTES},
    **{route: (VIDEO_QUALITY_OPTION,) for route in VIDEO_ROUTES},
    "/convert/pdf-split": (PDF_PAGE_RANGES_OPTION,),
    "/convert/pdf-compress": (PDF_COMPRESSION_OPTION,),
    "/convert/pdf-rotate": (PDF_ROTATION_OPTION, PDF_PAGE_RANGES_OPTION),
    "/convert/pdf-protect": (PDF_PASSWORD_OPTION,),
    "/convert/pdf-unlock": (PDF_PASSWORD_OPTION,),
    "/convert/pdf-edit": (
        PDF_EDIT_TEXT_OPTION,
        PDF_EDIT_PAGE_OPTION,
        PDF_EDIT_X_OPTION,
        PDF_EDIT_Y_OPTION,
        PDF_EDIT_FONT_SIZE_OPTION,
    ),
    "/convert/mp4-to-gif": (
        GIF_FPS_OPTION,
        GIF_WIDTH_OPTION,
        GIF_DURATION_OPTION,
    ),
    "/convert/mp4-to-webm": (WEBM_QUALITY_OPTION,),
    "/convert/pdf-organize": (PDF_PAGE_ORDER_OPTION,),
    "/convert/pdf-remove-pages": (PDF_PAGES_TO_DELETE_OPTION,),
    "/convert/pdf-extract-pages": (PDF_PAGES_TO_EXTRACT_OPTION,),
    "/convert/pdf-split-size": (PDF_MAX_SIZE_OPTION,),
    "/convert/pdf-compress-target": (PDF_TARGET_SIZE_OPTION,),
    "/convert/pdf-number-pages": (
        PDF_NUMBER_FORMAT_OPTION,
        PDF_NUMBER_POSITION_OPTION,
        PDF_NUMBER_START_OPTION,
        PDF_PAGE_RANGES_OPTION,
    ),
    "/convert/pdf-redact": (PDF_REDACT_TERMS_OPTION, PDF_REDACT_PATTERNS_OPTION),
    "/convert/pdf-to-pdfa": (PDFA_LEVEL_OPTION,),
    "/convert/pdf-sign": SIGNATURE_OPTIONS,
    "/convert/pdf-watermark": (
        WATERMARK_TEXT_OPTION,
        WATERMARK_OPACITY_OPTION,
        WATERMARK_POSITION_OPTION,
    ),
    "/convert/pdf-court-filing": (
        COURT_MAX_SIZE_OPTION,
        COURT_OCR_OPTION,
        COURT_PDFA_OPTION,
        COURT_NUMBERING_OPTION,
    ),
    "/convert/image-compress": (IMAGE_COMPRESSION_OPTION,),
    "/convert/image-resize": (
        IMAGE_RESIZE_MODE_OPTION,
        IMAGE_RESIZE_PERCENT_OPTION,
        IMAGE_RESIZE_WIDTH_OPTION,
        IMAGE_RESIZE_HEIGHT_OPTION,
    ),
    **{route: (OCR_LANGUAGE_OPTION,) for route in OCR_ROUTES},
    **{route: (CSV_SEPARATOR_OPTION,) for route in CSV_ROUTES},
}


def get_conversion_options(route: str) -> list[Option]:
    return [use_language_default(option) for option in CONVERSION_OPTIONS_BY_ROUTE.get(route, ())]


def use_language_default(option: Option) -> Option:
    default = option.get("language_defaults", {}).get(current_language().code)

    return option if default is None else {**option, "default": default}


def get_displayed_conversion_options(route: str) -> list[Option]:
    return [localize(show_choices_for_language(option)) for option in get_conversion_options(route)]


def show_choices_for_language(option: Option) -> Option:
    if "choices" not in option:
        return option

    language = current_language().code
    replaced_values = {
        choice["value"].removesuffix(f"_{language}")
        for choice in option["choices"]
        if choice.get("language") == language
    }
    choices = [
        choice
        for choice in option["choices"]
        if choice.get("language", language) == language and choice["value"] not in replaced_values
    ]

    return {**option, "choices": choices}


def sanitize_conversion_options(route: str, form) -> dict[str, object]:
    sanitized = {}

    for option in get_conversion_options(route):
        name = str(option["name"])
        value = form.get(name, option["default"])

        if option["type"] == "select":
            choices = option["choices"]
            allowed_values = {choice["value"] for choice in choices}

            if value not in allowed_values:
                value = option["default"]
        elif option["type"] == "number":
            value = sanitize_number_option(value, option)
        elif option["type"] == "password":
            value = str(value)[:500]
        elif option["type"] == "signature":
            value = str(value).strip()[:SIGNATURE_IMAGE_LENGTH]
        elif option["type"] == "text":
            value = str(value).strip()[:int(option.get("max_length", DEFAULT_TEXT_LENGTH))]

        sanitized[name] = value

    return sanitized


def sanitize_number_option(value, option: Option) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = int(option["default"])

    if option.get("min") is not None:
        number = max(number, int(option["min"]))

    if option.get("max") is not None:
        number = min(number, int(option["max"]))

    return str(number)
