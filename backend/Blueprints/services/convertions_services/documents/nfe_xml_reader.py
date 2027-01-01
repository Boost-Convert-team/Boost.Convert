import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

from lxml import etree


MAX_XML_BYTES = 10 * 1024 * 1024
NOTE_ROOTS = {"nfeProc", "NFe", "enviNFe"}
EVENT_ROOT = "procEventoNFe"
EVENT_REQUEST_ROOTS = {"evento", "envEvento"}
CANCELLATION_TYPES = {"110111", "110112"}
ACCEPTED_EVENT_STATUSES = {"135", "136", "155"}
AUTHORIZED_STATUSES = {"100", "150"}
CANCELLED_STATUSES = {"101", "151", "155"}
DENIED_STATUSES = {"110", "205", "301", "302", "303"}
TEST_ENVIRONMENT = "2"
DIRECTIONS = {"0": "Entrada", "1": "Saída"}
MODELS = {"55": "NF-e (55)", "65": "NFC-e (65)"}
KEY_PATTERN = re.compile(r"[0-9A-Z]{44}")
NUMBER_PATTERN = re.compile(r"-?\d{1,18}(?:\.\d{1,12})?")

CANCELLED = "Cancelada"
AUTHORIZED = "Autorizada"
DENIED = "Denegada"
TEST_NOTE = "Teste (sem valor fiscal)"
WITHOUT_PROTOCOL = "Sem protocolo de autorização"

BROKEN_XML = "O arquivo está corrompido ou não é um XML"
OVERSIZED_XML = "O arquivo é grande demais para ser uma nota fiscal"
UNSAFE_XML = "O XML tem uma estrutura que não existe em notas fiscais"
NOT_A_NOTE = "O XML não é de uma NF-e nem de uma NFC-e"
NOTE_WITHOUT_KEY = "A nota não tem uma chave de acesso válida"
OTHER_EVENT = "É um evento da nota (como carta de correção), e não a nota"
UNCONFIRMED_EVENT = "É um pedido de evento sem a confirmação da SEFAZ"
REFUSED_EVENT = "A SEFAZ não aceitou este cancelamento"
OTHER_DOCUMENT_REASONS = {
    "cteProc": "É um CT-e (conhecimento de transporte), e não uma NF-e",
    "CTe": "É um CT-e (conhecimento de transporte), e não uma NF-e",
    "mdfeProc": "É um MDF-e (manifesto de carga), e não uma NF-e",
    "MDFe": "É um MDF-e (manifesto de carga), e não uma NF-e",
    "CFe": "É um CF-e SAT (cupom fiscal), e não uma NF-e",
    "NFSe": "É uma NFS-e (nota de serviço), e não uma NF-e",
    "CompNfse": "É uma NFS-e (nota de serviço), e não uma NF-e",
    "ConsultarNfseResposta": "É uma NFS-e (nota de serviço), e não uma NF-e",
    "resNFe": "É só o resumo da nota, sem os produtos e os valores completos",
    "procInutNFe": "É uma inutilização de numeração, e não uma nota",
}


class UnreadableXmlError(Exception):
    pass


@dataclass(frozen=True)
class TaxValues:
    icms: float | None
    icms_st: float | None
    ipi: float | None
    pis: float | None
    cofins: float | None
    ibs: float | None
    cbs: float | None


@dataclass(frozen=True)
class Party:
    name: str
    document: str
    state: str


@dataclass(frozen=True)
class NoteItem:
    position: int | None
    code: str
    description: str
    ncm: str
    cfop: str
    unit: str
    quantity: float | None
    unit_price: float | None
    total: float | None
    discount: float | None
    tax_code: str
    taxes: TaxValues


@dataclass(frozen=True)
class Note:
    key: str
    number: int | str
    series: int | str
    model: str
    issued_at: datetime | None
    direction: str
    operation: str
    issuer: Party
    recipient: Party
    products: float | None
    freight: float | None
    discount: float | None
    taxes: TaxValues
    total: float | None
    status: str
    has_protocol: bool
    items: tuple[NoteItem, ...]


@dataclass(frozen=True)
class Cancellation:
    key: str


def read_fiscal_xml(content: bytes) -> list[Note] | Cancellation:
    root = parse_root(content)
    root_name = get_local_name(root)

    if root_name == EVENT_ROOT:
        return read_cancellation(root)

    if root_name in NOTE_ROOTS:
        return read_notes(root)

    if root_name in EVENT_REQUEST_ROOTS:
        raise UnreadableXmlError(UNCONFIRMED_EVENT)

    raise UnreadableXmlError(OTHER_DOCUMENT_REASONS.get(root_name, NOT_A_NOTE))


def parse_root(content: bytes) -> etree._Element:
    if len(content) > MAX_XML_BYTES:
        raise UnreadableXmlError(OVERSIZED_XML)

    try:
        root = etree.fromstring(content.strip(), build_parser())
    except (etree.XMLSyntaxError, ValueError) as error:
        raise UnreadableXmlError(BROKEN_XML) from error

    if root.getroottree().docinfo.doctype:
        raise UnreadableXmlError(UNSAFE_XML)

    return root


def build_parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        load_dtd=False,
        dtd_validation=False,
        no_network=True,
        huge_tree=False,
        remove_comments=True,
        remove_pis=True,
    )


def read_cancellation(root: etree._Element) -> Cancellation:
    if read_text(root, "evento/infEvento/tpEvento") not in CANCELLATION_TYPES:
        raise UnreadableXmlError(OTHER_EVENT)

    status = read_text(root, "retEvento/infEvento/cStat")

    if not status:
        raise UnreadableXmlError(UNCONFIRMED_EVENT)

    if status not in ACCEPTED_EVENT_STATUSES:
        raise UnreadableXmlError(REFUSED_EVENT)

    return Cancellation(read_text(root, "evento/infEvento/chNFe"))


def read_notes(root: etree._Element) -> list[Note]:
    protocol_status = read_text(root, "protNFe/infProt/cStat")
    notes = [read_note(information, protocol_status) for information in find_notes(root)]

    if not notes:
        raise UnreadableXmlError(NOT_A_NOTE)

    return notes


def find_notes(root: etree._Element) -> list[etree._Element]:
    if get_local_name(root) == "NFe":
        return find_all(root, "infNFe")

    return find_all(root, "NFe/infNFe")


def read_note(information: etree._Element, protocol_status: str) -> Note:
    model = read_text(information, "ide/mod")
    key = information.get("Id", "").strip().removeprefix("NFe")

    if model not in MODELS:
        raise UnreadableXmlError(NOT_A_NOTE)

    if KEY_PATTERN.fullmatch(key) is None:
        raise UnreadableXmlError(NOTE_WITHOUT_KEY)

    return Note(
        key=key,
        number=read_integer(information, "ide/nNF"),
        series=read_integer(information, "ide/serie"),
        model=MODELS[model],
        issued_at=read_issue_date(information),
        direction=DIRECTIONS.get(read_text(information, "ide/tpNF"), ""),
        operation=read_text(information, "ide/natOp"),
        issuer=read_party(information, "emit", "enderEmit"),
        recipient=read_party(information, "dest", "enderDest"),
        products=read_number(information, "total/ICMSTot/vProd"),
        freight=read_number(information, "total/ICMSTot/vFrete"),
        discount=read_number(information, "total/ICMSTot/vDesc"),
        taxes=read_note_taxes(information),
        total=read_number(information, "total/ICMSTot/vNF"),
        status=describe_status(read_text(information, "ide/tpAmb"), protocol_status),
        has_protocol=bool(protocol_status),
        items=tuple(read_item(detail) for detail in find_all(information, "det")),
    )


def describe_status(environment: str, protocol_status: str) -> str:
    if protocol_status in CANCELLED_STATUSES:
        return CANCELLED

    if environment == TEST_ENVIRONMENT:
        return TEST_NOTE

    if not protocol_status:
        return WITHOUT_PROTOCOL

    if protocol_status in AUTHORIZED_STATUSES:
        return AUTHORIZED

    if protocol_status in DENIED_STATUSES:
        return DENIED

    return f"Conferir (código {protocol_status})"


def read_party(information: etree._Element, party: str, address: str) -> Party:
    documents = (read_text(information, f"{party}/{name}") for name in ("CNPJ", "CPF", "idEstrangeiro"))

    return Party(
        name=read_text(information, f"{party}/xNome"),
        document=next(filter(None, documents), ""),
        state=read_text(information, f"{party}/{address}/UF"),
    )


def read_note_taxes(information: etree._Element) -> TaxValues:
    return TaxValues(
        icms=read_number(information, "total/ICMSTot/vICMS"),
        icms_st=read_number(information, "total/ICMSTot/vST"),
        ipi=read_number(information, "total/ICMSTot/vIPI"),
        pis=read_number(information, "total/ICMSTot/vPIS"),
        cofins=read_number(information, "total/ICMSTot/vCOFINS"),
        ibs=read_number(information, "total/IBSCBSTot/gIBS/vIBS"),
        cbs=read_number(information, "total/IBSCBSTot/gCBS/vCBS"),
    )


def read_item(detail: etree._Element) -> NoteItem:
    position = detail.get("nItem", "")

    return NoteItem(
        position=int(position) if position.isdecimal() else None,
        code=read_text(detail, "prod/cProd"),
        description=read_text(detail, "prod/xProd"),
        ncm=read_text(detail, "prod/NCM"),
        cfop=read_text(detail, "prod/CFOP"),
        unit=read_text(detail, "prod/uCom"),
        quantity=read_number(detail, "prod/qCom"),
        unit_price=read_number(detail, "prod/vUnCom"),
        total=read_number(detail, "prod/vProd"),
        discount=read_number(detail, "prod/vDesc"),
        tax_code=read_text(detail, "imposto/ICMS/*/CST") or read_text(detail, "imposto/ICMS/*/CSOSN"),
        taxes=read_item_taxes(detail),
    )


def read_item_taxes(detail: etree._Element) -> TaxValues:
    return TaxValues(
        icms=read_number(detail, "imposto/ICMS/*/vICMS"),
        icms_st=read_number(detail, "imposto/ICMS/*/vICMSST"),
        ipi=read_number(detail, "imposto/IPI/*/vIPI"),
        pis=read_number(detail, "imposto/PIS/*/vPIS"),
        cofins=read_number(detail, "imposto/COFINS/*/vCOFINS"),
        ibs=read_number(detail, "imposto/IBSCBS/gIBSCBS/vIBS"),
        cbs=read_number(detail, "imposto/IBSCBS/gIBSCBS/gCBS/vCBS"),
    )


def read_issue_date(information: etree._Element) -> datetime | None:
    text = read_text(information, "ide/dhEmi") or read_text(information, "ide/dEmi")

    try:
        return datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError:
        return None


def read_integer(element: etree._Element, path: str) -> int | str:
    text = read_text(element, path)

    return int(text) if text.isdecimal() else text


def read_number(element: etree._Element, path: str) -> float | None:
    text = read_text(element, path)

    return float(text) if NUMBER_PATTERN.fullmatch(text) else None


def read_text(element: etree._Element, path: str) -> str:
    return (element.findtext(ignore_namespaces(path)) or "").strip()


def find_all(element: etree._Element, path: str) -> list[etree._Element]:
    return element.findall(ignore_namespaces(path))


def ignore_namespaces(path: str) -> str:
    return "/".join(iterate_steps(path))


def iterate_steps(path: str) -> Iterator[str]:
    for name in path.split("/"):
        yield name if name == "*" else f"{{*}}{name}"


def get_local_name(element: etree._Element) -> str:
    return etree.QName(element).localname
