from dataclasses import dataclass
from typing import Callable

from Blueprints.converter_routes.registry.documents import DOCUMENT_CONVERTER_ROUTES


ROUTINE_TOOL_SLUGS = (
    "pdf-ocr",
    "pdf-compress",
    "pdf-compress-target",
    "pdf-number-pages",
    "pdf-watermark",
    "pdf-rotate",
    "pdf-remove-pages",
    "pdf-extract-pages",
    "pdf-to-pdfa",
)


@dataclass(frozen=True)
class RoutineStep:
    slug: str
    route: str
    convert_function: Callable
    pro_only: bool


def build_routine_steps() -> dict[str, RoutineStep]:
    routes_by_slug = {route.url_rule.removeprefix("/convert/"): route for route in DOCUMENT_CONVERTER_ROUTES}

    return {
        slug: RoutineStep(
            slug=slug,
            route=routes_by_slug[slug].url_rule,
            convert_function=routes_by_slug[slug].convert_function,
            pro_only=routes_by_slug[slug].pro_only,
        )
        for slug in ROUTINE_TOOL_SLUGS
    }


ROUTINE_STEPS_BY_SLUG = build_routine_steps()
