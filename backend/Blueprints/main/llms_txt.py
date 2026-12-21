from __future__ import annotations

from collections.abc import Iterable

from Blueprints.billing.plans import PlanOffer
from Blueprints.main.seo_catalog import CATEGORIES, GUIDES, PAGES, TOOL_SEO
from Blueprints.main.seo_helpers import SITE_NAME, public_url


SUMMARY = (
    "BoostConvert é um conversor de arquivos online em português do Brasil. Reúne "
    "ferramentas para converter, editar e organizar PDF, documentos, imagens, vídeos e "
    "áudios direto no navegador, sem instalar programas."
)
INSTITUTIONAL_KEYS = ("about", "security", "privacy", "terms", "contact")
INSTAGRAM_URL = "https://www.instagram.com/boost.convert/"


def build_llms_txt(
    *,
    offers: Iterable[PlanOffer],
    retention_minutes: int,
) -> str:
    sections = [
        f"# {SITE_NAME}",
        f"> {SUMMARY}",
        _facts_section(offers, retention_minutes),
        _tools_section(),
        _categories_section(),
        _guides_section(),
        _institutional_section(),
    ]

    return "\n\n".join(sections) + "\n"


def _facts_section(
    offers: Iterable[PlanOffer],
    retention_minutes: int,
) -> str:
    prices = ", ".join(f"{offer.title}: R$ {offer.price_label}" for offer in offers)
    facts = [
        "- Plano Free: gratuito, com limite de conversões a cada 24 horas e de tamanho por arquivo.",
        f"- {prices}. Pagamento único por Pix ou cartão, sem renovação automática.",
        f"- Arquivos enviados ficam em área temporária e são apagados em até {retention_minutes} minutos.",
        f"- Limites atualizados: {public_url('/planos')}",
    ]

    return "\n".join(facts)


def _tools_section() -> str:
    lines = [
        f"- [{record.h1}]({public_url(record.path)}): {record.description}"
        for record in TOOL_SEO.values()
        if record.status == "indexable"
    ]

    return "## Ferramentas principais\n" + "\n".join(lines)


def _categories_section() -> str:
    lines = [f"- [Todas as ferramentas]({public_url('/tools')})"]
    lines.extend(
        f"- [{hub.h1}]({public_url(hub.path)})"
        for hub in CATEGORIES.values()
        if hub.status == "indexable"
    )

    return "## Categorias\n" + "\n".join(lines)


def _guides_section() -> str:
    lines = [
        f"- [{guide.h1}]({public_url(guide.path)}): {guide.description}"
        for guide in GUIDES.values()
        if guide.status == "indexable"
    ]

    return "## Guias\n" + "\n".join(lines)


def _institutional_section() -> str:
    lines = [f"- [Planos]({public_url('/planos')})"]
    lines.extend(
        f"- [{PAGES[key].h1}]({public_url(PAGES[key].path)})"
        for key in INSTITUTIONAL_KEYS
    )
    lines.append(f"- Instagram: {INSTAGRAM_URL}")

    return "## Institucional\n" + "\n".join(lines)
