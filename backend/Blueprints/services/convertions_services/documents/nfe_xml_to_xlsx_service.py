import os
import zipfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from werkzeug.datastructures import FileStorage

from Blueprints.services.convertions_services.documents.nfe_xml_reader import (
    CANCELLED,
    MAX_XML_BYTES,
    Cancellation,
    Note,
    NoteItem,
    TaxValues,
    UnreadableXmlError,
    read_fiscal_xml,
)
from Blueprints.services.convertions_services.documents.spreadsheet_writer import write_workbook
from Blueprints.services.convertions_services.documents.tabular_data import FormattedNumber, SheetTable
from Blueprints.services.convertions_services.validation.file_security import validate_zip_archive


XML_EXTENSION = ".xml"
ZIP_EXTENSION = ".zip"
MAC_METADATA_FOLDER = "__MACOSX/"
ENCRYPTED_FLAG = 0x1
MONEY_FORMAT = "#,##0.00"
QUANTITY_FORMAT = "#,##0.0000"
UNIT_PRICE_FORMAT = "#,##0.00########"
DATE_FORMAT = "dd/mm/yyyy hh:mm"

NO_NOTES_MESSAGE = (
    "Nenhuma nota fiscal foi encontrada nos arquivos. Envie os XML da NF-e ou da NFC-e, ou um ZIP com eles."
)
BROKEN_ZIP = "O ZIP está corrompido ou passa do limite permitido"
ENCRYPTED_ENTRY = "O arquivo está protegido por senha dentro do ZIP"
NESTED_ZIP = "É um ZIP dentro de outro ZIP, abra e envie separado"
NOTE_NOT_SENT = "É o cancelamento da nota {key}, que não foi enviada"

TAX_HEADERS = ("ICMS", "ICMS ST", "IPI", "PIS", "COFINS", "IBS", "CBS")
NOTE_HEADERS = (
    "Chave de acesso",
    "Número",
    "Série",
    "Modelo",
    "Emissão",
    "Tipo",
    "Emitente",
    "CNPJ ou CPF do emitente",
    "UF do emitente",
    "Destinatário",
    "CNPJ ou CPF do destinatário",
    "UF do destinatário",
    "Natureza da operação",
    "Produtos",
    "Frete",
    "Desconto",
    *TAX_HEADERS,
    "Total da nota",
    "Situação",
    "Arquivo",
)
ITEM_HEADERS = (
    "Chave de acesso",
    "Número da nota",
    "Situação",
    "Item",
    "Código",
    "Descrição",
    "NCM",
    "CFOP",
    "Unidade",
    "Quantidade",
    "Valor unitário",
    "Valor total",
    "Desconto",
    "CST ou CSOSN",
    *TAX_HEADERS,
)
UNREAD_HEADERS = ("Arquivo", "Motivo")


@dataclass(frozen=True)
class XmlSource:
    name: str
    content: bytes = b""
    problem: str = ""


@dataclass(frozen=True)
class ListedNote:
    note: Note
    filename: str


@dataclass
class NoteCollection:
    notes: dict[str, ListedNote] = field(default_factory=dict)
    cancellations: dict[str, str] = field(default_factory=dict)
    unread: list[tuple[str, str]] = field(default_factory=list)


def convert_nfe_xml_xlsx(input_path, output_path, options=None) -> None:
    filenames = (options or {}).get("archive_filenames") or {}
    collection = collect_notes(iterate_sources(Path(input_path), Path(output_path), filenames))

    if not collection.notes:
        raise ValueError(NO_NOTES_MESSAGE)

    write_workbook(output_path, build_tables(collection))


def count_xml_files(files: Iterable[FileStorage]) -> int:
    return sum(count_file_xmls(file) for file in files)


def count_file_xmls(file: FileStorage) -> int:
    if get_extension(file.filename or "") != ZIP_EXTENSION:
        return 1

    position = file.stream.tell()

    try:
        with zipfile.ZipFile(file.stream) as archive:
            return sum(is_xml_entry(entry) for entry in archive.infolist())
    except zipfile.BadZipFile:
        return 1
    finally:
        file.stream.seek(position)


def iterate_sources(directory: Path, output_path: Path, filenames: dict[str, str]) -> Iterator[XmlSource]:
    resolved_output_path = output_path.resolve()

    for path in sorted(directory.resolve().iterdir()):
        if path == resolved_output_path or not path.is_file():
            continue

        name = filenames.get(path.name, path.name)
        extension = get_extension(path.name)

        if extension == XML_EXTENSION:
            yield read_xml_file(path, name)

        if extension == ZIP_EXTENSION:
            yield from read_zip_file(path, name)


def read_xml_file(path: Path, name: str) -> XmlSource:
    with open(path, "rb") as file:
        return XmlSource(name, file.read(MAX_XML_BYTES + 1))


def read_zip_file(path: Path, name: str) -> Iterator[XmlSource]:
    try:
        with zipfile.ZipFile(path) as archive:
            is_valid, _message = validate_zip_archive(archive)

            if not is_valid:
                yield XmlSource(name, problem=BROKEN_ZIP)
                return

            for entry in archive.infolist():
                yield from read_zip_entry(archive, entry, name)
    except zipfile.BadZipFile:
        yield XmlSource(name, problem=BROKEN_ZIP)


def read_zip_entry(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, archive_name: str) -> Iterator[XmlSource]:
    name = f"{archive_name} > {entry.filename}"

    if get_extension(entry.filename) == ZIP_EXTENSION:
        yield XmlSource(name, problem=NESTED_ZIP)
        return

    if not is_xml_entry(entry):
        return

    if entry.flag_bits & ENCRYPTED_FLAG:
        yield XmlSource(name, problem=ENCRYPTED_ENTRY)
        return

    yield read_entry_content(archive, entry, name)


def read_entry_content(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, name: str) -> XmlSource:
    try:
        with archive.open(entry) as file:
            return XmlSource(name, file.read(MAX_XML_BYTES + 1))
    except (zipfile.BadZipFile, NotImplementedError, EOFError, OSError, ValueError):
        return XmlSource(name, problem=BROKEN_ZIP)


def is_xml_entry(entry: zipfile.ZipInfo) -> bool:
    is_metadata = entry.filename.startswith(MAC_METADATA_FOLDER)

    return not entry.is_dir() and not is_metadata and get_extension(entry.filename) == XML_EXTENSION


def get_extension(filename: str) -> str:
    return os.path.splitext(filename)[1].lower()


def collect_notes(sources: Iterable[XmlSource]) -> NoteCollection:
    collection = NoteCollection()

    for source in sources:
        add_source(collection, source)

    apply_cancellations(collection)

    return collection


def add_source(collection: NoteCollection, source: XmlSource) -> None:
    if source.problem:
        collection.unread.append((source.name, source.problem))
        return

    try:
        document = read_fiscal_xml(source.content)
    except UnreadableXmlError as error:
        collection.unread.append((source.name, str(error)))
        return

    if isinstance(document, Cancellation):
        collection.cancellations.setdefault(document.key, source.name)
        return

    for note in document:
        add_note(collection, ListedNote(note, source.name))


def add_note(collection: NoteCollection, listed: ListedNote) -> None:
    known = collection.notes.get(listed.note.key)

    if known is None or (listed.note.has_protocol and not known.note.has_protocol):
        collection.notes[listed.note.key] = listed


def apply_cancellations(collection: NoteCollection) -> None:
    for key, filename in collection.cancellations.items():
        listed = collection.notes.get(key)

        if listed is None:
            collection.unread.append((filename, NOTE_NOT_SENT.format(key=key)))
            continue

        collection.notes[key] = replace(listed, note=replace(listed.note, status=CANCELLED))


def build_tables(collection: NoteCollection) -> list[SheetTable]:
    listed_notes = sorted(collection.notes.values(), key=get_note_order)
    tables = [
        SheetTable("Notas", [NOTE_HEADERS, *map(build_note_row, listed_notes)]),
        SheetTable("Itens", [ITEM_HEADERS, *build_item_rows(listed_notes)]),
    ]

    if collection.unread:
        tables.append(SheetTable("Não lidos", [UNREAD_HEADERS, *collection.unread]))

    return tables


def get_note_order(listed: ListedNote) -> tuple[datetime, str]:
    return listed.note.issued_at or datetime.max, listed.note.key


def build_note_row(listed: ListedNote) -> Sequence[object]:
    note = listed.note

    return (
        note.key,
        note.number,
        note.series,
        note.model,
        format_value(note.issued_at, DATE_FORMAT),
        note.direction,
        note.issuer.name,
        note.issuer.document,
        note.issuer.state,
        note.recipient.name,
        note.recipient.document,
        note.recipient.state,
        note.operation,
        format_value(note.products, MONEY_FORMAT),
        format_value(note.freight, MONEY_FORMAT),
        format_value(note.discount, MONEY_FORMAT),
        *build_tax_cells(note.taxes),
        format_value(note.total, MONEY_FORMAT),
        note.status,
        listed.filename,
    )


def build_item_rows(listed_notes: Iterable[ListedNote]) -> Iterator[Sequence[object]]:
    for listed in listed_notes:
        for item in listed.note.items:
            yield build_item_row(listed.note, item)


def build_item_row(note: Note, item: NoteItem) -> Sequence[object]:
    return (
        note.key,
        note.number,
        note.status,
        item.position,
        item.code,
        item.description,
        item.ncm,
        item.cfop,
        item.unit,
        format_value(item.quantity, QUANTITY_FORMAT),
        format_value(item.unit_price, UNIT_PRICE_FORMAT),
        format_value(item.total, MONEY_FORMAT),
        format_value(item.discount, MONEY_FORMAT),
        item.tax_code,
        *build_tax_cells(item.taxes),
    )


def build_tax_cells(taxes: TaxValues) -> Iterator[FormattedNumber | None]:
    values = (
        taxes.icms,
        taxes.icms_st,
        taxes.ipi,
        taxes.pis,
        taxes.cofins,
        taxes.ibs,
        taxes.cbs,
    )

    return (format_value(value, MONEY_FORMAT) for value in values)


def format_value(value: float | datetime | None, number_format: str) -> FormattedNumber | None:
    return None if value is None else FormattedNumber(value, number_format)
