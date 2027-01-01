from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from i18n.messages import translate
from i18n.request_language import current_language


PUBLIC_ORIGIN = "https://boostconvert.com.br"
SITE_NAME = "BoostConvert"
SEARCH_NAME = "Boost Convert"
ALTERNATE_NAMES = (SITE_NAME, "Boost.Convert")
ORGANIZATION_ID = f"{PUBLIC_ORIGIN}/#organization"
WEBSITE_ID = f"{PUBLIC_ORIGIN}/#website"
SUPPORT_EMAIL = "boostconvertsuporte@gmail.com"
LOGO_PATH = "/static/img/boost-convert-logo-clean.png"
DEFAULT_DESCRIPTION = (
    "Converta PDF, documentos, imagens, vídeos e áudios online no BoostConvert. "
    "Use ferramentas no navegador, sem instalar programas."
)
# Runtime, account and processing URLs are useful to the product but have no
# standalone search value. security.py also applies this list to JSON and error
# responses, where an HTML meta tag is not available.
PRIVATE_PATH_PREFIXES = (
    "/admin",
    "/api/",
    "/cadastro",
    "/conta",
    "/convert/",
    "/conversions/",
    "/dashboard",
    "/drive/",
    "/enviar",
    "/equipe",
    "/esqueci-senha",
    "/login",
    "/logout",
    "/pedidos",
    "/redefinir-senha",
    "/registrar",
    "/rotinas",
)


def get_public_origin() -> str:
    """Return the single production origin used by every SEO signal.

    It never follows the inbound Host, which varies behind nginx and in health
    checks, so canonicals, Open Graph URLs and the sitemap always point at production.
    """
    return PUBLIC_ORIGIN


def public_url(path: str = "/") -> str:
    normalized_path = f"/{str(path or '').lstrip('/')}"
    if normalized_path != "/":
        normalized_path = normalized_path.rstrip("/")
    return f"{get_public_origin()}{normalized_path}"


def robots_for_path(path: str) -> str:
    normalized = str(path or "/").rstrip("/") or "/"
    if any(
        normalized == prefix.rstrip("/") or normalized.startswith(f"{prefix.rstrip('/')}/")
        for prefix in PRIVATE_PATH_PREFIXES
    ):
        return "noindex, follow"
    return "index, follow"


def serialize_date(value: date | datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def build_seo(
    *,
    title: str,
    meta_description: str,
    path: str,
    robots: str = "index, follow",
    schemas: Iterable[dict[str, Any]] = (),
    og_image: str | None = None,
    **content: Any,
) -> dict[str, Any]:
    return {
        "title": title,
        "meta_description": meta_description,
        "canonical_url": public_url(path),
        "robots": robots,
        "og_image": og_image or public_url(LOGO_PATH),
        "schemas": list(schemas),
        **content,
    }


def organization_schema() -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "@id": ORGANIZATION_ID,
        "name": SEARCH_NAME,
        "alternateName": list(ALTERNATE_NAMES),
        "url": public_url("/"),
        "logo": {
            "@type": "ImageObject",
            "url": public_url(LOGO_PATH),
            "width": 1280,
            "height": 256,
        },
        "email": SUPPORT_EMAIL,
        "contactPoint": {
            "@type": "ContactPoint",
            "contactType": "customer support",
            "email": SUPPORT_EMAIL,
            "availableLanguage": "pt-BR",
            "url": public_url("/contact"),
        },
        "sameAs": ["https://www.instagram.com/boost.convert/"],
    }


def organization_reference() -> dict[str, str]:
    return {
        "@type": "Organization",
        "@id": ORGANIZATION_ID,
        "name": SEARCH_NAME,
        "url": public_url("/"),
    }


def website_schema() -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "@id": WEBSITE_ID,
        "name": SEARCH_NAME,
        "alternateName": list(ALTERNATE_NAMES),
        "url": public_url("/"),
        "inLanguage": current_language().html_tag,
        "publisher": organization_reference(),
    }


def free_offer_schema() -> dict[str, Any]:
    return {
        "@type": "Offer",
        "name": "Free",
        "price": "0",
        "priceCurrency": "BRL",
        "availability": "https://schema.org/InStock",
    }


def pro_offer_schema(
    *,
    name: str,
    price: Decimal,
    months: int,
) -> dict[str, Any]:
    return {
        "@type": "Offer",
        "name": name,
        "price": f"{price:.2f}",
        "priceCurrency": "BRL",
        "availability": "https://schema.org/InStock",
        "url": public_url("/planos"),
        "priceSpecification": {
            "@type": "UnitPriceSpecification",
            "price": f"{price:.2f}",
            "priceCurrency": "BRL",
            "billingDuration": f"P{months}M",
        },
    }


def web_application_schema(
    seo: Mapping[str, Any],
    *,
    offers: Iterable[dict[str, Any]],
    is_free: bool = True,
) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "WebApplication",
        "name": seo.get("h1") or seo.get("title") or SITE_NAME,
        "description": seo.get("meta_description") or DEFAULT_DESCRIPTION,
        "url": seo.get("canonical_url") or public_url("/tools"),
        "applicationCategory": "UtilitiesApplication",
        "operatingSystem": "Web",
        "browserRequirements": translate("Requer um navegador moderno com JavaScript."),
        "inLanguage": current_language().html_tag,
        "isAccessibleForFree": is_free,
        "offers": list(offers),
        "publisher": organization_reference(),
    }


def collection_page_schema(
    seo: Mapping[str, Any],
    items: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": seo.get("h1") or seo.get("title"),
        "description": seo.get("meta_description"),
        "url": seo.get("canonical_url"),
        "inLanguage": current_language().html_tag,
        "isPartOf": {"@id": WEBSITE_ID},
        "mainEntity": {
            "@type": "ItemList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": position,
                    "name": item.get("name", ""),
                    "url": item.get("url", ""),
                }
                for position, item in enumerate(items, start=1)
            ],
        },
    }


def breadcrumb_schema(breadcrumbs: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    items = []
    for position, breadcrumb in enumerate(breadcrumbs, start=1):
        item = {
            "@type": "ListItem",
            "position": position,
            "name": breadcrumb.get("name", ""),
        }
        if breadcrumb.get("url"):
            item["item"] = breadcrumb["url"]
        items.append(item)
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": items,
    }


def faq_schema(faqs: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": item.get("question", ""),
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": item.get("answer", ""),
                },
            }
            for item in faqs
            if item.get("question") and item.get("answer")
        ],
    }


def article_schema(guide: Mapping[str, Any], canonical_url: str) -> dict[str, Any]:
    updated_at = serialize_date(guide.get("updated_at"))
    published_at = serialize_date(guide.get("published_at") or guide.get("updated_at"))
    return {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": guide.get("h1") or guide.get("title"),
        "description": guide.get("meta_description"),
        "url": canonical_url,
        "mainEntityOfPage": canonical_url,
        "inLanguage": current_language().html_tag,
        "datePublished": published_at,
        "dateModified": updated_at,
        "image": public_url(LOGO_PATH),
        "author": organization_reference(),
        "publisher": organization_reference(),
    }
