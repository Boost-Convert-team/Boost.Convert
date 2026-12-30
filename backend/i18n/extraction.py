import ast
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, nodes

from Blueprints.main.format_profiles import _GENERIC_PROFILE, FORMAT_PROFILES
from Blueprints.main.guide_content import GUIDE_CONTENT
from Blueprints.main.seo_catalog import _COMMON_SECURITY, _SPECIAL_ACTIONS, CATEGORIES, GUIDES, PAGES, TOOL_SEO
from Blueprints.main.tools_registry import TOOLS
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import CONVERSION_CATEGORIES
from Blueprints.services.convertions_services.conversion_rules.conversion_options import CONVERSION_OPTIONS_BY_ROUTE
from Blueprints.services.convertions_services.errors.conversion_errors import (
    DEFAULT_CONVERSION_ERROR,
    ENGLISH_MESSAGE_PATTERN,
    build_friendly_message_from_text,
)
from i18n.messages import map_texts

BACKEND_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = BACKEND_ROOT.parent / "frontend"
TEMPLATES_ROOT = FRONTEND_ROOT / "templates"
SCRIPTS_ROOT = FRONTEND_ROOT / "static" / "js"

PORTUGUESE_TEMPLATES = frozenset({"admin.html"})
SERVER_MODULES = frozenset({"commands.py", "config.py", "settings.py"})
CATALOG_MODULES = frozenset(
    {
        "conversion_options.py",
        "format_profiles.py",
        "guide_content.py",
        "llms_txt.py",
        "seo_catalog.py",
        "seo_helpers.py",
        "tools_registry.py",
    }
)
PORTUGUESE_FOLDER = "admin"
CONVERSION_FOLDER = "convertions_services"
SITE_MARKER = "translate"
MESSAGE_MARKER = "translatable"
LABEL_CONSTRUCTORS = frozenset({"FriendlyConversionError"})
SILENT_FUNCTIONS = frozenset({"debug", "info", "warning", "error", "exception", "getLogger", "RuntimeWarning"})

SCRIPT_CALL_PATTERN = re.compile(r'\btranslat(?:e|able)\(\s*"((?:[^"\\]|\\.)*)"')
SENTENCE_PATTERN = re.compile(r"[A-ZÀ-Ú\d{].*\s.*[.!?]", re.DOTALL)
MESSAGE_START_PATTERN = re.compile(r"[A-ZÀ-Ú\d{]")
PLACEHOLDER_PATTERN = re.compile(r"\{\w+\}")
WORD_PATTERN = re.compile(r"[A-Za-zÀ-ú]+")
NEUTRAL_WORDS = frozenset(
    """
    AAC API AVI Android Boost BoostConvert CMO CNPJ CPF CSV Convert DOC DOCX Drive Excel FLAC Free GIF Google HEIC HTML JPEG JPG JSON
    MD MKV MOV MP3 MP4 Markdown ODP ODS ODT OGG PDF PNG PPT PPTX PRO PowerPoint R SVG TXT WAV WEBM WEBP
    WMA WebM WebP Word XLS XLSX ZIP Instagram fps kHz kbps px Mbps MB GB Diagonal Original MP a A x h min b
    """.split()
)


@dataclass(frozen=True)
class Sources:
    site: frozenset[str]
    tools: frozenset[str]
    guides: frozenset[str]
    messages: frozenset[str]
    browser: frozenset[str]

    def by_area(self) -> dict[str, frozenset[str]]:
        areas = {
            "browser": self.browser,
            "messages": self.messages,
            "tools": self.tools - self.messages,
            "guides": self.guides - self.messages - self.tools,
        }
        areas["site"] = self.site.difference(self.messages, areas["tools"], areas["guides"])

        return areas


def collect_sources() -> Sources:
    marked, messages = collect_python_sources()

    return Sources(
        site=keep_translatable([*collect_template_sources(), *marked, *collect_page_records()]),
        tools=keep_translatable(collect_tool_records()),
        guides=keep_translatable([*collect_texts(dict(GUIDES)), *collect_texts(dict(GUIDE_CONTENT))]),
        messages=keep_translatable(messages),
        browser=keep_translatable(collect_script_sources()),
    )


def keep_translatable(texts: Iterable[str]) -> frozenset[str]:
    return frozenset(text for text in texts if not is_language_neutral(text))


def is_language_neutral(text: str) -> bool:
    words = WORD_PATTERN.findall(PLACEHOLDER_PATTERN.sub(" ", text))

    return all(word in NEUTRAL_WORDS for word in words)


def collect_template_sources() -> Iterator[str]:
    environment = Environment()

    for path in TEMPLATES_ROOT.rglob("*.html"):
        if path.name in PORTUGUESE_TEMPLATES:
            continue

        tree = environment.parse(path.read_text(encoding="utf-8"))

        for call in tree.find_all(nodes.Call):
            if is_translation_call(call) and isinstance(call.args[0], nodes.Const):
                yield call.args[0].value


def is_translation_call(call: nodes.Call) -> bool:
    return isinstance(call.node, nodes.Name) and call.node.name == "_"


def collect_script_sources() -> Iterator[str]:
    for path in SCRIPTS_ROOT.glob("*.js"):
        for match in SCRIPT_CALL_PATTERN.finditer(path.read_text(encoding="utf-8")):
            yield match[1]


def collect_page_records() -> Iterator[str]:
    yield from collect_texts(dict(PAGES))
    yield from collect_texts(dict(CATEGORIES))
    yield from (category.name for category in CATEGORIES.values())


def collect_tool_records() -> Iterator[str]:
    yield from collect_texts(dict(TOOL_SEO))
    yield from collect_texts([_GENERIC_PROFILE, dict(FORMAT_PROFILES), _COMMON_SECURITY, dict(_SPECIAL_ACTIONS)])
    yield from collect_texts(CONVERSION_OPTIONS_BY_ROUTE)

    for tool in (tool for tools in TOOLS.values() for tool in tools):
        yield str(tool["name"])
        yield str(tool["description"])


def collect_texts(value: object) -> list[str]:
    texts: list[str] = []

    def remember(text: str) -> str:
        texts.append(text)

        return text

    map_texts(value, remember)

    return texts


def collect_python_sources() -> tuple[set[str], set[str]]:
    marked: set[str] = set()
    messages = set(CONVERSION_CATEGORIES)

    for path in list_python_modules():
        collector = PythonTextCollector()
        collector.visit(ast.parse(path.read_text(encoding="utf-8")))
        marked |= collector.site_texts
        messages |= collector.message_texts

        if path.name not in CATALOG_MODULES | SERVER_MODULES:
            messages |= describe_messages(collector.sentences, CONVERSION_FOLDER in path.parts)

    return marked, messages


def list_python_modules() -> list[Path]:
    paths = [*BACKEND_ROOT.glob("*.py"), *(BACKEND_ROOT / "Blueprints").rglob("*.py")]

    return [path for path in paths if PORTUGUESE_FOLDER not in path.parts]


def describe_messages(sentences: set[str], is_conversion_module: bool) -> set[str]:
    if not is_conversion_module:
        return {sentence for sentence in sentences if not ENGLISH_MESSAGE_PATTERN.search(sentence)}

    messages = set()

    for sentence in sentences:
        friendly = build_friendly_message_from_text(sentence)

        if friendly.message != DEFAULT_CONVERSION_ERROR or sentence == DEFAULT_CONVERSION_ERROR:
            messages |= {friendly.title, friendly.message, friendly.recovery}

    return messages


class PythonTextCollector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.site_texts: set[str] = set()
        self.message_texts: set[str] = set()
        self.sentences: set[str] = set()

    def visit_Expr(self, node: ast.Expr) -> None:
        if not isinstance(node.value, ast.Constant):
            self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = get_call_name(node)

        if name in SILENT_FUNCTIONS:
            return

        texts = [read_text(argument) for argument in node.args if is_text(argument)]

        if name == SITE_MARKER and texts:
            self.site_texts.add(texts[0])

        if name == MESSAGE_MARKER and texts:
            self.message_texts.add(texts[0])

        if name in {SITE_MARKER, MESSAGE_MARKER}:
            return

        if name in LABEL_CONSTRUCTORS:
            self.sentences.update(texts)

        self.generic_visit(node)

    def visit_Raise(self, node: ast.Raise) -> None:
        if isinstance(node.exc, ast.Call):
            texts = [read_text(argument) for argument in node.exc.args if is_text(argument)]
            self.sentences.update(text for text in texts if MESSAGE_START_PATTERN.match(text))

        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self.keep_sentence(node.value)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        self.keep_sentence(read_text(node))

        for part in node.values:
            if isinstance(part, ast.FormattedValue):
                self.visit(part)

    def keep_sentence(self, text: str) -> None:
        if SENTENCE_PATTERN.fullmatch(text):
            self.sentences.add(text)


def get_call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Attribute):
        return node.func.attr

    return getattr(node.func, "id", "")


def is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str))


def read_text(node: ast.AST) -> str:
    if isinstance(node, ast.Constant):
        return str(node.value)

    position = 0
    text = ""

    for part in node.values:
        if isinstance(part, ast.Constant):
            text += part.value
            continue

        text += f"{{{position}}}"
        position += 1

    return text
