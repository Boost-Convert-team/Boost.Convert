import re
import sys
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from i18n.catalog import list_areas, read_area
from i18n.extraction import PORTUGUESE_TEMPLATES, TEMPLATES_ROOT, collect_sources, is_language_neutral
from i18n.languages import TRANSLATED_LANGUAGES

SYNC_HINT = "rode `python -m i18n.sync` em backend e traduza os textos vazios"
PLACEHOLDER_PATTERN = re.compile(r"\{\w+\}")
TAG_PATTERN = re.compile(r"</?[a-z]+")
JINJA_PATTERN = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.DOTALL)
TEXT_ATTRIBUTES = frozenset({"alt", "aria-label", "data-hero-phrases", "placeholder", "title"})
WORD_PATTERN = re.compile(r"[A-Za-zÀ-ú]{2,}")
PORTUGUESE_ONLY_WORDS = re.compile(r"\b(?:não|você|seus?|suas?|baixar|envie|arquivos?|então|ção|são)\b", re.IGNORECASE)
UNTRANSLATED_TEXTS = frozenset({"article", "Admin", "Arthur", "Lucas", "Nerih", "Vitor", "boostconvertsuporte@gmail.com"})


class CatalogTests(unittest.TestCase):
    def test_every_text_is_in_its_catalog(self) -> None:
        for area, sources in collect_sources().by_area().items():
            with self.subTest(area=area):
                catalog = set(read_area(area))

                self.assertEqual([], sorted(sources - catalog), f"Faltam textos: {SYNC_HINT}")
                self.assertEqual([], sorted(catalog - sources), f"Sobram textos: {SYNC_HINT}")

    def test_every_text_has_both_translations(self) -> None:
        for area, source, entry in iterate_entries():
            with self.subTest(area=area, source=source):
                self.assertEqual(set(TRANSLATED_LANGUAGES), set(entry))
                self.assertTrue(all(text.strip() for text in entry.values()), SYNC_HINT)

    def test_placeholders_and_tags_match_the_source(self) -> None:
        for area, source, entry in iterate_entries():
            for language, text in entry.items():
                with self.subTest(area=area, language=language, source=source):
                    for pattern in (PLACEHOLDER_PATTERN, TAG_PATTERN):
                        self.assertEqual(Counter(pattern.findall(source)), Counter(pattern.findall(text)))

    def test_same_text_has_the_same_translation_in_every_area(self) -> None:
        seen: dict[str, dict[str, str]] = {}

        for area, source, entry in iterate_entries():
            with self.subTest(area=area, source=source):
                self.assertEqual(seen.setdefault(source, entry), entry)

    def test_translations_have_no_portuguese_words(self) -> None:
        for area, source, entry in iterate_entries():
            with self.subTest(area=area, source=source):
                self.assertNotRegex(entry["en"], PORTUGUESE_ONLY_WORDS)
                self.assertNotRegex(entry["es"].replace(" su ", " "), PORTUGUESE_ONLY_WORDS)


class TemplateTests(unittest.TestCase):
    def test_no_visible_text_is_left_outside_the_translation_call(self) -> None:
        for path in TEMPLATES_ROOT.rglob("*.html"):
            if path.name in PORTUGUESE_TEMPLATES:
                continue

            collector = VisibleTextCollector()
            collector.feed(JINJA_PATTERN.sub(" ", path.read_text(encoding="utf-8")))

            with self.subTest(template=path.name):
                self.assertEqual([], [text for text in collector.texts if needs_translation(text)])


class VisibleTextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        self.texts.extend(value for name, value in attributes if value and name in TEXT_ATTRIBUTES)

    def handle_data(self, data: str) -> None:
        if self.lasttag != "script":
            self.texts.append(data.strip())


def iterate_entries():
    for area in list_areas():
        for source, entry in read_area(area).items():
            yield area, source, entry


def needs_translation(text: str) -> bool:
    return bool(WORD_PATTERN.search(text)) and text not in UNTRANSLATED_TEXTS and not is_language_neutral(text)


if __name__ == "__main__":
    unittest.main()
