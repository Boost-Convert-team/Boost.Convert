import json

from i18n.catalog import TRANSLATIONS_FOLDER, Entry, list_areas, read_area
from i18n.extraction import collect_sources
from i18n.languages import TRANSLATED_LANGUAGES

UNTRANSLATED = dict.fromkeys(TRANSLATED_LANGUAGES, "")


def sync_catalogs() -> list[str]:
    known = {source: entry for area in list_areas() for source, entry in read_area(area).items()}

    for area, sources in collect_sources().by_area().items():
        current = read_area(area)
        write_area(area, {source: current.get(source) or known.get(source) or UNTRANSLATED for source in sorted(sources)})

    return find_untranslated()


def write_area(area: str, entries: dict[str, Entry]) -> None:
    text = json.dumps(entries, ensure_ascii=False, indent=2)
    (TRANSLATIONS_FOLDER / f"{area}.json").write_text(f"{text}\n", encoding="utf-8", newline="\n")


def find_untranslated() -> list[str]:
    return [
        f"{area}: {source}"
        for area in list_areas()
        for source, entry in read_area(area).items()
        if not all(entry.get(language) for language in TRANSLATED_LANGUAGES)
    ]


if __name__ == "__main__":
    untranslated = sync_catalogs()
    print(f"{len(untranslated)} textos sem tradução em i18n/translations")
    print("\n".join(untranslated))
