from flask import url_for

from Blueprints.main.tools_registry import TOOLS
from Blueprints.services.convertions_services.conversion_rules.conversion_options import CONVERSION_OPTIONS_BY_ROUTE
from i18n.messages import translate


MOST_USED_ROUTES = (
    "/convert/pdf-to-docx",
    "/convert/docx-to-pdf",
    "/convert/images-to-pdf",
    "/convert/pdf-compress",
    "/convert/image-compress",
    "/convert/jpg-to-pdf",
    "/convert/pdf-to-jpg",
    "/convert/heic-to-jpg",
    "/convert/png-to-jpg",
    "/convert/jpg-to-png",
    "/convert/image-resize",
    "/convert/mp4-to-mp3",
)
SINGLE_FILE_UNSUPPORTED_ROUTES = {"/convert/pdf-merge"}
FREE_INPUT_OPTION_TYPES = {"text", "password", "signature"}
ROUTES_THAT_NEED_A_CHOICE = {"/convert/image-resize"}
OUTPUT_LABELS = {"pdfa": "PDF/A"}


def build_smart_drop_catalog() -> list[dict]:
    catalog = []
    seen_routes = set()

    for category, category_tools in TOOLS.items():
        for tool in category_tools:
            route = tool.get("route", "")

            if route in seen_routes or not is_single_file_route(route):
                continue

            seen_routes.add(route)
            catalog.append(build_catalog_entry(tool, category))

    return sorted(catalog, key=get_popularity_rank)


def is_single_file_route(route: str) -> bool:
    return route.startswith("/convert/") and route not in SINGLE_FILE_UNSUPPORTED_ROUTES


def build_catalog_entry(tool: dict, category: str) -> dict:
    route = tool["route"]
    slug = route.removeprefix("/convert/")

    return {
        "name": format_conversion_label(tool["name"]),
        "output": get_conversion_output_label(tool["name"], slug),
        "category": category,
        "route": route,
        "page_url": url_for("home.converter_tool", slug=slug),
        "extensions": sorted(parse_accept_extensions(tool.get("accept", ""))),
        "pro_only": bool(tool.get("pro_only")),
        "needs_options": route_needs_user_choice(route),
    }


def get_popularity_rank(entry: dict) -> int:
    if entry["route"] in MOST_USED_ROUTES:
        return MOST_USED_ROUTES.index(entry["route"])

    return len(MOST_USED_ROUTES)


def route_needs_user_choice(route: str) -> bool:
    if route in ROUTES_THAT_NEED_A_CHOICE:
        return True

    options = CONVERSION_OPTIONS_BY_ROUTE.get(route, ())

    return any(option["type"] in FREE_INPUT_OPTION_TYPES for option in options)


def get_tools_for_extension(extension: str, is_pro: bool) -> list[dict]:
    return [
        {**entry, "submit_directly": can_submit_directly(entry, is_pro)}
        for entry in build_smart_drop_catalog()
        if extension in entry["extensions"]
    ]


def can_submit_directly(entry: dict, is_pro: bool) -> bool:
    if entry["needs_options"]:
        return False

    return is_pro or not entry["pro_only"]


def parse_accept_extensions(accept: str) -> set[str]:
    extensions = set()

    for value in str(accept).split(","):
        value = value.strip().lower()

        if value.startswith("."):
            extensions.add(value.lstrip("."))

    return extensions


def format_conversion_label(name: str) -> str:
    source, separator, target = translate(name).partition(" -> ")

    if not separator:
        return source

    return translate("{source} para {target}", source=source, target=target)


def get_conversion_output_label(name: str, slug: str) -> str:
    name = translate(name)

    if " -> " in name:
        output = name.split(" -> ", 1)[1].strip().upper()
        return add_tool_prefix(name, output)

    if "-to-" in slug:
        output = slug.split("-to-", 1)[1]
        return OUTPUT_LABELS.get(output, output.replace("-", " ").upper())

    return format_conversion_label(name)


def add_tool_prefix(name: str, output: str) -> str:
    if ":" not in name:
        return output

    prefix = name.split(":", 1)[0].strip()

    return f"{output} ({prefix})"

