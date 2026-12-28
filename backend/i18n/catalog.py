import json
from functools import lru_cache
from pathlib import Path

from i18n.languages import TRANSLATED_LANGUAGES

TRANSLATIONS_FOLDER = Path(__file__).parent / "translations"
BROWSER_AREA = "browser"
MESSAGES_AREA = "messages"

Entry = dict[str, str]


def read_area(area: str) -> dict[str, Entry]:
    path = TRANSLATIONS_FOLDER / f"{area}.json"

    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def list_areas() -> list[str]:
    return sorted(path.stem for path in TRANSLATIONS_FOLDER.glob("*.json"))


@lru_cache(maxsize=1)
def load_catalogs() -> dict[str, dict[str, str]]:
    entries = {source: entry for area in list_areas() for source, entry in read_area(area).items()}

    return {
        language: {source: entry[language] for source, entry in entries.items()}
        for language in TRANSLATED_LANGUAGES
    }
