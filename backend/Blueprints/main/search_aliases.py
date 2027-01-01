import re

WORD_ALIASES: dict[str, dict[str, str]] = {
    "en": {
        "aac": "audio sound music song",
        "avi": "video movie",
        "compress": "compress reduce shrink smaller size optimize",
        "csv": "excel spreadsheet table data",
        "doc": "word document text old",
        "docx": "word document text",
        "edit": "edit change modify",
        "files": "files folder package archive",
        "flac": "audio sound music song lossless",
        "gif": "animation animated image",
        "heic": "iphone photo picture image",
        "html": "web page website browser",
        "image": "image photo picture",
        "images": "image photo picture",
        "jpg": "jpeg photo picture image",
        "json": "data api table",
        "md": "markdown text document",
        "merge": "merge combine join unite put together",
        "mkv": "video movie",
        "mov": "video iphone quicktime movie",
        "mp3": "audio sound music song",
        "mp4": "video movie",
        "odp": "libreoffice openoffice presentation slides",
        "ods": "libreoffice openoffice spreadsheet table",
        "odt": "libreoffice openoffice document text",
        "ogg": "audio sound music song",
        "pdf": "document file",
        "png": "image picture photo",
        "ppt": "powerpoint presentation slides old",
        "pptx": "powerpoint presentation slides",
        "resize": "resize scale width height dimensions percent",
        "split": "split separate cut divide",
        "svg": "vector image icon",
        "txt": "text plain document",
        "wav": "audio sound music song",
        "webm": "video web",
        "webp": "image picture photo web",
        "wma": "audio sound music song windows media",
        "xls": "excel spreadsheet table old",
        "xlsx": "excel spreadsheet table",
        "zip": "zip archive compress package",
    },
    "es": {
        "aac": "audio sonido musica cancion",
        "avi": "video pelicula",
        "compress": "comprimir reducir achicar bajar peso optimizar",
        "csv": "excel hoja de calculo planilla tabla datos",
        "doc": "word documento texto antiguo",
        "docx": "word documento texto",
        "edit": "editar cambiar modificar",
        "files": "archivos carpeta paquete",
        "flac": "audio sonido musica cancion sin perdida",
        "gif": "animacion animado imagen",
        "heic": "iphone foto imagen",
        "html": "pagina web sitio navegador",
        "image": "imagen foto",
        "images": "imagen imagenes foto fotos",
        "jpg": "jpeg foto imagen",
        "json": "datos api tabla",
        "md": "markdown texto documento",
        "merge": "unir juntar combinar fusionar",
        "mkv": "video pelicula",
        "mov": "video iphone quicktime pelicula",
        "mp3": "audio sonido musica cancion",
        "mp4": "video pelicula",
        "odp": "libreoffice openoffice presentacion diapositivas",
        "ods": "libreoffice openoffice hoja de calculo planilla tabla",
        "odt": "libreoffice openoffice documento texto",
        "ogg": "audio sonido musica cancion",
        "pdf": "documento archivo",
        "png": "imagen foto",
        "ppt": "powerpoint presentacion diapositivas antiguo",
        "pptx": "powerpoint presentacion diapositivas",
        "resize": "redimensionar cambiar tamano ancho alto porcentaje",
        "split": "dividir separar cortar partir",
        "svg": "vector imagen icono",
        "txt": "texto plano documento",
        "wav": "audio sonido musica cancion",
        "webm": "video web",
        "webp": "imagen foto web",
        "wma": "audio sonido musica cancion windows media",
        "xls": "excel hoja de calculo planilla tabla antiguo",
        "xlsx": "excel hoja de calculo planilla tabla",
        "zip": "zip comprimir paquete",
    },
}

TOOL_ALIASES: dict[str, dict[str, str]] = {
    "en": {
        "mp4-to-mp3": "extract audio from video video to audio",
        "mp4-to-wav": "extract audio from video video to audio",
        "pdf-compress-target": "compress pdf to size limit 5mb 10mb reduce pdf maximum size target",
        "pdf-edit": "add text to pdf write on pdf",
        "pdf-extract-images": "extract images from pdf save photos export pictures",
        "pdf-extract-pages": "extract pages from pdf save page copy pages keep pages",
        "pdf-number-pages": "number pages add page numbers to pdf numbering pagination",
        "pdf-ocr": "ocr scanned pdf recognize text searchable scanner",
        "pdf-ocr-docx": "ocr scanned pdf to word editable text",
        "pdf-ocr-txt": "ocr scanned pdf to text image to text",
        "pdf-organize": "reorder pages rearrange organize pdf move pages change order sort",
        "pdf-protect": "protect pdf password encrypt lock pdf",
        "pdf-redact": "redact pdf black out hide text blackout cover text censor remove personal data anonymize blur",
        "pdf-remove-pages": "remove pages from pdf delete pages erase page take out pages",
        "pdf-rotate": "rotate pdf turn pages flip orientation",
        "pdf-sign": "sign pdf signature draw signature initials esign",
        "pdf-split-size": "split pdf by size parts mb limit",
        "nfe-xml-to-xlsx": "invoice xml to excel nfe brazilian invoice accounting taxes",
        "pdf-court-filing": "court filing prepare documents for court lawyer evidence exhibits e-filing",
        "pdf-to-pdfa": "pdf to pdfa pdf a archive archiving",
        "pdf-unlock": "unlock pdf remove password from pdf decrypt",
        "pdf-watermark": "watermark stamp confidential add watermark to pdf",
    },
    "es": {
        "mp4-to-mp3": "extraer audio de video video a audio",
        "mp4-to-wav": "extraer audio de video video a audio",
        "pdf-compress-target": "comprimir pdf a un tamano limite 5mb 10mb reducir pdf tamano maximo",
        "pdf-edit": "agregar texto al pdf escribir en pdf",
        "pdf-extract-images": "extraer imagenes de pdf guardar fotos exportar imagenes",
        "pdf-extract-pages": "extraer paginas de pdf guardar pagina copiar paginas sacar paginas",
        "pdf-number-pages": "numerar paginas de pdf agregar numeros de pagina foliar paginar",
        "pdf-ocr": "ocr pdf escaneado reconocer texto buscable escaner",
        "pdf-ocr-docx": "ocr pdf escaneado a word texto editable",
        "pdf-ocr-txt": "ocr pdf escaneado a texto imagen a texto",
        "pdf-organize": "reordenar paginas organizar pdf mover paginas cambiar orden",
        "pdf-protect": "proteger pdf contrasena clave cifrar bloquear pdf",
        "pdf-redact": "tachar pdf censurar ocultar texto tapar datos borrar datos personales anonimizar franja negra",
        "pdf-remove-pages": "eliminar paginas de pdf borrar paginas quitar pagina sacar hojas",
        "pdf-rotate": "rotar pdf girar paginas voltear",
        "pdf-sign": "firmar pdf firma dibujar firma rubrica",
        "pdf-split-size": "dividir pdf por tamano partes mb limite",
        "nfe-xml-to-xlsx": "factura xml a excel nfe contador contabilidad impuestos",
        "pdf-court-filing": "tribunal preparar documentos juzgado abogado demanda escrito pruebas",
        "pdf-to-pdfa": "pdf a pdfa pdf a archivar archivo",
        "pdf-unlock": "desbloquear pdf quitar contrasena de pdf clave",
        "pdf-watermark": "marca de agua sello confidencial agregar marca de agua a pdf",
    },
}

GENERAL_ALIASES: dict[str, str] = {
    "en": "convert converter conversion change turn file tool",
    "es": "convertir convertidor conversor conversion cambiar pasar archivo herramienta",
}

TARGET_WORDS: dict[str, str] = {
    "en": "to",
    "es": "a",
}


def build_language_aliases(slug: str, language: str) -> str:
    words = WORD_ALIASES[language]
    aliases = [GENERAL_ALIASES[language], TOOL_ALIASES[language].get(slug, "")]
    aliases += [words[token] for token in re.findall(r"[a-z0-9]+", slug) if token in words]

    if "-to-" in slug:
        aliases.append(build_conversion_aliases(slug, language))

    return " ".join(alias for alias in aliases if alias)


def build_conversion_aliases(slug: str, language: str) -> str:
    words = WORD_ALIASES[language]
    source, target = slug.split("-to-", 1)
    source_names = [source, *words.get(source, "").split()[:1]]
    target_names = [target, *words.get(target, "").split()[:1]]

    return " ".join(
        f"{source_name} {TARGET_WORDS[language]} {target_name}"
        for source_name in source_names
        for target_name in target_names
    )
