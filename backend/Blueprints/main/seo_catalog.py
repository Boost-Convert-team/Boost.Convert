"""Declarative SEO catalog for BoostConvert public pages.

This module is deliberately independent from ``tools_registry`` and from every
conversion service.  It describes public SEO content, but it does not decide
whether a converter exists or how a conversion is performed.  Integrations
must validate a slug against the functional registry before using the fallback
builder for a public page.

All exported records are frozen dataclasses and all catalog mappings are read
only.  Records can be converted with :func:`dataclasses.asdict` or with the
JSON-friendly :func:`as_serializable_dict` helper.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass, replace
from datetime import date
import re
from types import MappingProxyType
from typing import Any, Literal, Mapping

from Blueprints.main.format_profiles import get_format_profile
from Blueprints.main.seo_helpers import public_url
from i18n.cache import cached_by_language
from i18n.markers import translatable
from i18n.messages import localize, translate


SeoStatus = Literal["draft", "indexable", "noindex", "retired"]
UPDATED_AT = date(2026, 12, 21)
NEW_GUIDES_UPDATED_AT = date(2026, 12, 22)
SEARCH_NAME_UPDATED_AT = date(2026, 12, 30)


@dataclass(frozen=True, slots=True)
class HowToStep:
    """One visible step in a converter or guide how-to section."""

    position: int
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class FaqItem:
    """A visible FAQ entry; schema must reuse this exact content."""

    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class ToolSeo:
    """SEO content for one already-existing functional converter."""

    slug: str
    category: str
    title: str
    description: str
    h1: str
    intro: str
    how_to: tuple[HowToStep, ...]
    benefits: tuple[str, ...]
    technical_notes: tuple[str, ...]
    accepted_formats: tuple[str, ...]
    output_formats: tuple[str, ...]
    limitations: tuple[str, ...]
    security: tuple[str, ...]
    faq: tuple[FaqItem, ...]
    related_tools: tuple[str, ...]
    related_guides: tuple[str, ...]
    updated_at: date
    status: SeoStatus

    @property
    def path(self) -> str:
        return f"/tools/{self.slug}"

    @property
    def meta_description(self) -> str:
        return self.description


@dataclass(frozen=True, slots=True)
class CategorySeo:
    """Metadata and editorial introduction for a topical hub."""

    key: str
    path: str
    name: str
    title: str
    description: str
    h1: str
    intro: str
    editorial_points: tuple[str, ...]
    updated_at: date
    status: SeoStatus


@dataclass(frozen=True, slots=True)
class GuideSeo:
    """Planning record for an evergreen guide."""

    slug: str
    title: str
    description: str
    h1: str
    summary: str
    primary_tool: str
    related_tools: tuple[str, ...]
    outline: tuple[str, ...]
    updated_at: date
    status: SeoStatus

    @property
    def path(self) -> str:
        return f"/guides/{self.slug}"


@dataclass(frozen=True, slots=True)
class PageSeo:
    """Metadata for a public institutional or collection page."""

    key: str
    path: str
    title: str
    description: str
    h1: str
    intro: str
    updated_at: date
    status: SeoStatus
    robots: str = "index, follow"


_CATEGORIES = {
    "pdf": CategorySeo(
        key="pdf",
        path="/pdf-tools",
        name="PDF",
        title="Ferramentas de PDF Online | BoostConvert",
        description=(
            "Converta, comprima, junte e divida arquivos PDF online. Encontre as "
            "ferramentas de PDF disponíveis no BoostConvert."
        ),
        h1="Ferramentas de PDF Online",
        intro=(
            "Reúna tarefas comuns com PDF em um só lugar: transformar documentos, "
            "gerar imagens, reduzir a estrutura do arquivo, juntar páginas ou separar "
            "intervalos. Cada ferramenta informa os formatos e as limitações do processo."
        ),
        editorial_points=(
            "Conversões de PDF para documentos e imagens",
            "Organização de páginas com união e divisão",
            "Compressão estrutural e ferramentas de proteção",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "documents": CategorySeo(
        key="documents",
        path="/document-tools",
        name="Documentos",
        title="Conversores de Documentos Online | BoostConvert",
        description=(
            "Converta Word, planilhas, apresentações, textos e outros documentos entre "
            "os formatos disponíveis no BoostConvert."
        ),
        h1="Conversores de Documentos Online",
        intro=(
            "Acesse conversores para documentos de texto, planilhas, apresentações e "
            "formatos abertos. A compatibilidade final pode variar conforme fontes, "
            "recursos e estrutura presentes no arquivo original."
        ),
        editorial_points=(
            "Word, PDF e documentos de texto",
            "Planilhas CSV, XLS, XLSX e ODS",
            "Apresentações PPT, PPTX e ODP",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "images": CategorySeo(
        key="images",
        path="/image-tools",
        name="Imagens",
        title="Conversores de Imagens Online | BoostConvert",
        description=(
            "Converta imagens JPG, PNG, WebP, HEIC e SVG online. Compare formatos e "
            "escolha a saída adequada para compatibilidade, transparência ou publicação."
        ),
        h1="Conversores de Imagens Online",
        intro=(
            "Transforme imagens entre formatos raster e formatos compatíveis com a web. "
            "Antes de converter, considere transparência, compressão e suporte do programa "
            "em que o arquivo será usado."
        ),
        editorial_points=(
            "Conversões entre JPG, PNG e WebP",
            "Compatibilidade para fotos HEIC",
            "Saídas raster para arquivos SVG",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "video": CategorySeo(
        key="video",
        path="/video-tools",
        name="Vídeos",
        title="Conversores de Vídeo Online | BoostConvert",
        description=(
            "Converta vídeos MP4, MOV, AVI, MKV e WebM ou extraia o áudio de arquivos "
            "compatíveis usando as ferramentas do BoostConvert."
        ),
        h1="Conversores de Vídeo Online",
        intro=(
            "Converta contêineres de vídeo e prepare arquivos para diferentes players, "
            "dispositivos e fluxos de publicação. O tempo de processamento depende da "
            "duração, do tamanho e dos codecs do arquivo enviado."
        ),
        editorial_points=(
            "Conversões para MP4 e WebM",
            "Extração de áudio de vídeo",
            "Criação de GIF a partir de MP4",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "audio": CategorySeo(
        key="audio",
        path="/audio-tools",
        name="Áudios",
        title="Conversores de Áudio Online | BoostConvert",
        description=(
            "Converta arquivos MP3, WAV, FLAC, AAC, OGG e WMA entre os formatos de "
            "áudio disponíveis no BoostConvert."
        ),
        h1="Conversores de Áudio Online",
        intro=(
            "Prepare áudios para reprodução, compartilhamento ou edição. Formatos com "
            "perdas, como MP3, priorizam arquivos menores; WAV e FLAC atendem fluxos em "
            "que a preservação do sinal tem maior importância."
        ),
        editorial_points=(
            "Conversões para MP3",
            "Conversões entre WAV e FLAC",
            "Compatibilidade para AAC, OGG e WMA",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
}
CATEGORIES: Mapping[str, CategorySeo] = MappingProxyType(_CATEGORIES)
HUBS = CATEGORIES


_PAGES = {
    "home": PageSeo(
        key="home",
        path="/",
        title="Boost Convert | Conversores de Arquivos Online",
        description=(
            "Converta documentos, PDFs, imagens, vídeos e áudios online com as ferramentas "
            "disponíveis no Boost Convert."
        ),
        h1="Converta seus arquivos online",
        intro=(
            "Escolha uma ferramenta, envie um formato compatível e acompanhe o processamento "
            "até o download do resultado."
        ),
        updated_at=SEARCH_NAME_UPDATED_AT,
        status="indexable",
    ),
    "tools": PageSeo(
        key="tools",
        path="/tools",
        title="Todas as Ferramentas Online | BoostConvert",
        description=(
            "Veja todos os conversores e utilitários de PDF, documentos, imagens, vídeos e "
            "áudios disponíveis no BoostConvert."
        ),
        h1="Todas as ferramentas",
        intro="Encontre uma ferramenta por categoria ou pelo formato que você precisa converter.",
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "guides": PageSeo(
        key="guides",
        path="/guides",
        title="Guias de Conversão de Arquivos | BoostConvert",
        description=(
            "Aprenda a converter arquivos e a escolher formatos com os guias práticos do "
            "BoostConvert."
        ),
        h1="Guias de conversão de arquivos",
        intro=(
            "Tutoriais objetivos sobre conversão, compatibilidade e escolha de formatos "
            "para tarefas do dia a dia."
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "blog": PageSeo(
        key="blog",
        path="/blog",
        title="Blog BoostConvert | Arquivos, Formatos e Produtividade",
        description=(
            "Leia análises, novidades e conteúdos sobre formatos de arquivo, produtividade "
            "digital e conversão online."
        ),
        h1="Blog BoostConvert",
        intro="Conteúdo editorial, estudos e novidades sobre arquivos e produtividade digital.",
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "about": PageSeo(
        key="about",
        path="/sobre-nos",
        title="Sobre o Boost Convert | Nossa História e Missão",
        description=(
            "Conheça o Boost Convert, sua história, sua equipe e a missão de tornar tarefas "
            "com arquivos mais acessíveis."
        ),
        h1="Sobre o Boost Convert",
        intro="Conheça a história, as pessoas e os princípios que orientam o Boost Convert.",
        updated_at=SEARCH_NAME_UPDATED_AT,
        status="indexable",
    ),
    "security": PageSeo(
        key="security",
        path="/security",
        title="Segurança de Arquivos | BoostConvert",
        description=(
            "Entenda como o BoostConvert processa, protege e remove arquivos temporários "
            "durante uma conversão."
        ),
        h1="Como protegemos seus arquivos",
        intro=(
            "Conheça o fluxo de armazenamento temporário, acesso ao download e remoção dos "
            "arquivos usados nas conversões."
        ),
        updated_at=date(2027, 1, 1),
        status="indexable",
    ),
    "privacy": PageSeo(
        key="privacy",
        path="/privacy",
        title="Política de Privacidade | BoostConvert",
        description=(
            "Saiba quais dados o BoostConvert trata, por que eles são usados e quais são "
            "os seus direitos de privacidade."
        ),
        h1="Política de Privacidade",
        intro="Informações sobre tratamento de dados, retenção, finalidades e direitos do usuário.",
        updated_at=date(2027, 1, 1),
        status="indexable",
    ),
    "contact": PageSeo(
        key="contact",
        path="/contact",
        title="Contato e Suporte | BoostConvert",
        description="Entre em contato com o BoostConvert para suporte, dúvidas ou solicitações.",
        h1="Entre em contato",
        intro="Use os canais oficiais informados nesta página para falar com a equipe.",
        updated_at=date(2026, 10, 9),
        status="indexable",
    ),
    "terms": PageSeo(
        key="terms",
        path="/terms",
        title="Termos de Uso | BoostConvert",
        description=(
            "Consulte as condições de uso, responsabilidades e limites aplicáveis às "
            "ferramentas do BoostConvert."
        ),
        h1="Termos de Uso",
        intro="Condições para uso responsável das ferramentas e dos serviços do BoostConvert.",
        updated_at=date(2026, 12, 20),
        status="indexable",
    ),
}
PAGES: Mapping[str, PageSeo] = MappingProxyType(_PAGES)
INSTITUTIONAL_PAGES: Mapping[str, PageSeo] = MappingProxyType(
    {key: _PAGES[key] for key in ("about", "security", "privacy", "contact", "terms")}
)


_GUIDES = {
    "como-converter-pdf-para-word": GuideSeo(
        slug="como-converter-pdf-para-word",
        title="Como Converter PDF para Word: Guia Prático | BoostConvert",
        description=(
            "Aprenda como converter PDF para Word, quando o DOCX fica editável e quais "
            "ajustes podem ser necessários em documentos complexos."
        ),
        h1="Como converter PDF para Word",
        summary=(
            "Um guia para transformar PDF em DOCX e revisar o resultado de acordo com o "
            "tipo de conteúdo do documento."
        ),
        primary_tool="pdf-to-docx",
        related_tools=("docx-to-pdf", "pdf-to-txt", "pdf-to-jpg"),
        outline=(
            "Quando converter PDF para Word",
            "Passo a passo da conversão",
            "PDF com texto versus PDF escaneado",
            "Como revisar fontes, tabelas e quebras de página",
            "Perguntas frequentes",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-reduzir-pdf": GuideSeo(
        slug="como-reduzir-pdf",
        title="Como Reduzir o Tamanho de um PDF | BoostConvert",
        description=(
            "Veja como reduzir um PDF, por que o resultado varia e o que conferir antes de "
            "enviar ou arquivar o documento."
        ),
        h1="Como reduzir o tamanho de um PDF",
        summary=(
            "Entenda o que pode ocupar espaço em um PDF e como usar a compressão sem assumir "
            "uma redução fixa para todos os arquivos."
        ),
        primary_tool="pdf-compress",
        related_tools=("pdf-merge", "pdf-split", "pdf-to-jpg"),
        outline=(
            "O que aumenta o tamanho de um PDF",
            "Como comprimir o arquivo",
            "Por que alguns PDFs reduzem mais que outros",
            "Como conferir o documento compactado",
            "Alternativas quando o arquivo continua grande",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-transformar-jpg-em-pdf": GuideSeo(
        slug="como-transformar-jpg-em-pdf",
        title="Como Transformar JPG em PDF | BoostConvert",
        description=(
            "Aprenda a transformar imagens JPG em PDF e organize fotos ou páginas para "
            "compartilhar em um único formato."
        ),
        h1="Como transformar JPG em PDF",
        summary="Passo a passo para criar um PDF a partir de imagens JPG e revisar o arquivo final.",
        primary_tool="jpg-to-pdf",
        related_tools=("images-to-pdf", "jpg-to-png", "pdf-merge"),
        outline=(
            "Quando usar PDF em vez de imagens separadas",
            "Como preparar as imagens JPG",
            "Passo a passo da conversão",
            "Ordem, orientação e legibilidade",
            "Como compartilhar o PDF criado",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "jpg-vs-png-vs-webp": GuideSeo(
        slug="jpg-vs-png-vs-webp",
        title="JPG vs PNG vs WebP: Qual Formato Usar? | BoostConvert",
        description=(
            "Compare JPG, PNG e WebP em transparência, compressão, compatibilidade e usos "
            "comuns antes de converter suas imagens."
        ),
        h1="JPG vs PNG vs WebP",
        summary=(
            "Uma comparação prática entre três formatos de imagem para escolher a melhor "
            "saída para fotos, interfaces e páginas web."
        ),
        primary_tool="jpg-to-webp",
        related_tools=("jpg-to-png", "png-to-jpg", "png-to-webp", "webp-to-jpg"),
        outline=(
            "Como funciona a compressão em cada formato",
            "Transparência e cores",
            "Compatibilidade com navegadores e aplicativos",
            "Melhores usos para JPG, PNG e WebP",
            "Quando uma conversão não reduz o arquivo",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-converter-mp4-para-mp3": GuideSeo(
        slug="como-converter-mp4-para-mp3",
        title="Como Converter MP4 para MP3 | BoostConvert",
        description=(
            "Aprenda a extrair o áudio de um vídeo MP4 em MP3 e entenda como a taxa de bits "
            "influencia o arquivo final."
        ),
        h1="Como converter MP4 para MP3",
        summary=(
            "Guia para extrair uma faixa de áudio de um MP4 e escolher uma taxa de bits "
            "compatível com o uso pretendido."
        ),
        primary_tool="mp4-to-mp3",
        related_tools=("mp4-to-wav", "wav-to-mp3", "mp3-to-wav"),
        outline=(
            "O que acontece ao converter vídeo em áudio",
            "Passo a passo da conversão",
            "Como escolher a taxa de bits do MP3",
            "Limites de qualidade da fonte",
            "Uso responsável de conteúdo protegido",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-abrir-heic": GuideSeo(
        slug="como-abrir-heic",
        title="Como Abrir Arquivo HEIC no Celular ou PC | BoostConvert",
        description=(
            "Entenda o formato HEIC e veja como convertê-lo para JPG quando um dispositivo "
            "ou aplicativo não consegue abrir a foto."
        ),
        h1="Como abrir arquivo HEIC",
        summary=(
            "Um guia sobre compatibilidade HEIC e conversão para formatos mais amplamente "
            "aceitos, como JPG e PNG."
        ),
        primary_tool="heic-to-jpg",
        related_tools=("heic-to-png", "jpg-to-png", "images-to-pdf"),
        outline=(
            "O que é um arquivo HEIC",
            "Onde o formato é usado",
            "Como abrir HEIC em diferentes dispositivos",
            "Como converter HEIC para JPG",
            "Metadados, transparência e qualidade",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-juntar-pdf": GuideSeo(
        slug="como-juntar-pdf",
        title="Como Juntar PDF em um Único Arquivo | BoostConvert",
        description=(
            "Veja como juntar vários PDFs em um só arquivo, na ordem certa, e o que fazer com "
            "PDFs com senha, páginas de lado ou resultado grande demais."
        ),
        h1="Como juntar PDF em um único arquivo",
        summary=(
            "Um passo a passo para unir documentos em um PDF só, escolher a ordem das partes "
            "e resolver os problemas mais comuns antes de enviar."
        ),
        primary_tool="pdf-merge",
        related_tools=("pdf-compress", "pdf-unlock", "pdf-remove-pages", "pdf-organize"),
        outline=(
            "Quando faz sentido juntar PDFs",
            "Como juntar PDF no BoostConvert",
            "Quantos PDFs dá para juntar de uma vez?",
            "PDF com senha, páginas de lado e arquivo final grande",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-dividir-pdf": GuideSeo(
        slug="como-dividir-pdf",
        title="Como Dividir PDF e Separar Páginas | BoostConvert",
        description=(
            "Aprenda a dividir um PDF em vários arquivos, escolher páginas e intervalos como "
            "1-3,5 e quando remover ou reordenar páginas no lugar."
        ),
        h1="Como dividir PDF e separar páginas",
        summary=(
            "Um guia para separar só as páginas que importam, escrever intervalos de páginas "
            "e escolher a ferramenta certa para cada caso."
        ),
        primary_tool="pdf-split",
        related_tools=("pdf-extract-pages", "pdf-remove-pages", "pdf-split-size", "pdf-organize"),
        outline=(
            "Para que serve dividir um PDF",
            "Como dividir PDF no BoostConvert",
            "Como escrever páginas e intervalos",
            "Dividir, remover ou reordenar: qual ferramenta usar",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-enviar-arquivo-grande-por-email": GuideSeo(
        slug="como-enviar-arquivo-grande-por-email",
        title="Como Enviar Arquivo Grande por E-mail | BoostConvert",
        description=(
            "O Gmail aceita anexos de até 25 MB. Veja como diminuir PDF, fotos e áudios para "
            "caber no e-mail e quando é melhor mandar um link."
        ),
        h1="Como enviar arquivo grande por e-mail",
        summary=(
            "Limites de anexo do Gmail e do Outlook e o jeito certo de diminuir cada tipo de "
            "arquivo antes de enviar."
        ),
        primary_tool="pdf-compress",
        related_tools=("image-compress", "image-resize", "wav-to-mp3", "files-to-zip", "pdf-split"),
        outline=(
            "Por que o e-mail recusa arquivos grandes",
            "Como diminuir cada tipo de arquivo",
            "Passo a passo para mandar um PDF grande por e-mail",
            "Quando é melhor usar um link",
        ),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "como-enviar-video-grande-pelo-whatsapp": GuideSeo(
        slug="como-enviar-video-grande-pelo-whatsapp",
        title="Como Enviar Vídeo Grande pelo WhatsApp | BoostConvert",
        description=(
            "O vídeo não vai no WhatsApp? Veja como diminuir o tamanho, enviar como documento "
            "sem perder qualidade e resolver vídeos MOV que não abrem."
        ),
        h1="Como enviar vídeo grande pelo WhatsApp",
        summary=(
            "Como deixar o vídeo menor antes de enviar, quando mandar como documento e o que "
            "fazer quando o vídeo não abre no outro celular."
        ),
        primary_tool="mov-to-mp4",
        related_tools=("mp4-to-mp3", "mkv-to-mp4", "avi-to-mp4", "mp4-to-gif"),
        outline=(
            "Por que o vídeo não vai ou chega com qualidade ruim",
            "Como deixar o vídeo menor antes de enviar",
            "Como enviar o vídeo sem perder qualidade",
            "Vídeo do iPhone em MOV que não abre",
            "Quando mandar só o áudio",
        ),
        updated_at=NEW_GUIDES_UPDATED_AT,
        status="indexable",
    ),
    "como-assinar-pdf": GuideSeo(
        slug="como-assinar-pdf",
        title="Como Assinar PDF Online de Graça pelo gov.br | BoostConvert",
        description=(
            "Veja como assinar um PDF de graça pelo gov.br, como preparar o arquivo antes e o "
            "que não fazer depois para a assinatura continuar válida."
        ),
        h1="Como assinar PDF online de graça",
        summary=(
            "O passo a passo da assinatura eletrônica do gov.br, como deixar o PDF pronto antes "
            "e os erros que invalidam um documento assinado."
        ),
        primary_tool="pdf-merge",
        related_tools=("pdf-sign", "pdf-remove-pages", "pdf-compress", "docx-to-pdf"),
        outline=(
            "Assinatura eletrônica e foto da assinatura são coisas diferentes",
            "Prepare o PDF antes de assinar",
            "Como assinar o PDF pelo gov.br",
            "O que não fazer depois de assinar",
            "E se pedirem assinatura à mão?",
        ),
        updated_at=NEW_GUIDES_UPDATED_AT,
        status="indexable",
    ),
}
GUIDES: Mapping[str, GuideSeo] = MappingProxyType(_GUIDES)


_COMMON_SECURITY = (
    "O arquivo enviado fica temporariamente em uma área privada usada pelo fluxo de conversão.",
    "O download só é servido quando o resultado pertence à área privada de conversões; após o download, a remoção dos arquivos é acionada.",
    "Resultados concluídos ou com falha que não forem baixados ficam sujeitos à rotina automática de limpeza configurada pela plataforma.",
)


def _steps(select_text: str, result_text: str) -> tuple[HowToStep, ...]:
    return (
        HowToStep(1, "Selecione o arquivo", select_text),
        HowToStep(2, "Inicie o processamento", "Confira as opções disponíveis e clique para converter."),
        HowToStep(3, "Baixe o resultado", result_text),
    )


def _faq(*items: tuple[str, str]) -> tuple[FaqItem, ...]:
    return tuple(FaqItem(question, answer) for question, answer in items)


_TOOL_SEO = {
    "pdf-to-docx": ToolSeo(
        slug="pdf-to-docx",
        category="pdf",
        title="Converter PDF para Word Online Grátis | BoostConvert",
        description=(
            "Converta PDF para Word online e gere um arquivo DOCX editável. Documentos "
            "complexos ou escaneados podem exigir ajustes depois da conversão."
        ),
        h1="Converter PDF para Word Online",
        intro=(
            "Transforme um arquivo PDF em um documento Word no formato DOCX diretamente pelo "
            "navegador. PDFs com texto selecionável tendem a oferecer mais conteúdo editável; "
            "layouts complexos e páginas escaneadas podem ser preservados visualmente."
        ),
        how_to=_steps(
            "Escolha um arquivo PDF compatível no seu dispositivo.",
            "Abra o DOCX no Word ou em outro editor compatível e revise o conteúdo.",
        ),
        benefits=(
            "Cria um arquivo DOCX que pode ser aberto em editores de texto compatíveis.",
            "Ajuda a reaproveitar textos e estruturas presentes em PDFs digitais.",
            "Não exige instalar um conversor no dispositivo.",
            "Mantém o upload no início da página para um fluxo direto.",
        ),
        technical_notes=(
            "O formato de entrada é PDF e a saída é um único arquivo DOCX.",
            "A capacidade de editar depende de como texto, fontes, imagens e páginas foram construídos no PDF.",
            "Quando a estrutura não pode ser reconstruída com segurança, partes do documento podem ser preservadas como conteúdo visual.",
        ),
        accepted_formats=("PDF",),
        output_formats=("DOCX",),
        limitations=(
            "Esta conversão não reconhece texto em imagens; para PDF escaneado, use o OCR de PDF para Word do plano PRO.",
            "Tabelas, colunas, fontes incorporadas e quebras de página podem mudar no DOCX.",
            "PDFs protegidos, corrompidos ou com recursos não suportados podem falhar.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "O Word gerado fica totalmente editável?",
                "A editabilidade depende do PDF. Texto digital costuma ser mais fácil de reconstruir; páginas escaneadas ou muito complexas podem permanecer como elementos visuais e exigir ajustes.",
            ),
            (
                "O conversor reconhece texto de PDF escaneado?",
                "Esta conversão não faz OCR: em documentos escaneados, a página pode ser preservada como imagem. Para transformar o texto escaneado em texto editável, use a ferramenta OCR de PDF para Word, disponível no plano PRO.",
            ),
            (
                "A formatação do PDF será idêntica no DOCX?",
                "Não há garantia de fidelidade total. Fontes, tabelas, colunas e elementos posicionados podem se comportar de forma diferente em um editor Word.",
            ),
        ),
        related_tools=("pdf-ocr-docx", "docx-to-pdf", "pdf-to-txt", "pdf-compress", "pdf-merge"),
        related_guides=("como-converter-pdf-para-word", "como-reduzir-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "docx-to-pdf": ToolSeo(
        slug="docx-to-pdf",
        category="documents",
        title="Converter Word para PDF Online Grátis | BoostConvert",
        description=(
            "Converta um documento Word DOCX para PDF online. Revise o resultado quando o "
            "arquivo usar fontes, campos ou recursos específicos do editor original."
        ),
        h1="Converter Word para PDF Online",
        intro=(
            "Transforme documentos DOCX em PDF para compartilhar uma versão de layout fixo. "
            "A conversão interpreta o conteúdo do arquivo, por isso fontes ausentes e recursos "
            "avançados podem produzir diferenças no resultado."
        ),
        how_to=_steps(
            "Escolha um documento Word no formato DOCX.",
            "Baixe o PDF e confira páginas, fontes, imagens e quebras antes de compartilhar.",
        ),
        benefits=(
            "Gera uma versão PDF adequada para leitura e compartilhamento.",
            "Evita que o destinatário precise editar o documento para visualizá-lo.",
            "Funciona pelo navegador, sem exigir instalação local.",
            "Mantém o DOCX original separado do arquivo convertido.",
        ),
        technical_notes=(
            "A entrada aceita é DOCX e a saída é PDF.",
            "O mecanismo tenta renderizar texto, imagens, tabelas e paginação do documento.",
            "A aparência depende das fontes e dos recursos presentes no DOCX.",
        ),
        accepted_formats=("DOCX",),
        output_formats=("PDF",),
        limitations=(
            "Macros, campos dinâmicos, objetos incorporados e recursos específicos do Word podem não ser reproduzidos.",
            "Fontes indisponíveis no ambiente de conversão podem ser substituídas.",
            "Documentos corrompidos ou protegidos podem não ser processados.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Converter DOCX para PDF altera o arquivo Word original?",
                "Não. O processo gera um novo PDF e não modifica o documento DOCX armazenado no seu dispositivo.",
            ),
            (
                "As fontes do Word ficam iguais no PDF?",
                "Isso depende da disponibilidade e da incorporação das fontes. Quando uma fonte não pode ser usada, pode ocorrer substituição e mudança de espaçamento.",
            ),
            (
                "Preciso ter o Microsoft Word instalado?",
                "Não. A conversão é executada pela plataforma; você só precisa de um navegador para enviar o DOCX e baixar o PDF.",
            ),
        ),
        related_tools=("pdf-to-docx", "doc-to-pdf", "odt-to-pdf", "pdf-compress", "pdf-merge"),
        related_guides=("como-converter-pdf-para-word", "como-reduzir-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "pdf-compress": ToolSeo(
        slug="pdf-compress",
        category="pdf",
        title="Comprimir PDF Online Grátis | BoostConvert",
        description=(
            "Reduza o tamanho de um PDF online, inclusive de documentos digitalizados. Escolha "
            "entre compressão leve, equilibrada ou forte."
        ),
        h1="Comprimir PDF Online",
        intro=(
            "Crie uma versão menor do PDF, com as imagens ajustadas ao nível escolhido e a "
            "estrutura do arquivo compactada. PDFs digitalizados costumam reduzir bastante; "
            "PDFs só com texto ou já otimizados podem diminuir pouco."
        ),
        how_to=_steps(
            "Selecione o PDF cujo tamanho você deseja reduzir.",
            "Baixe o novo PDF, compare o tamanho e confira todas as páginas.",
        ),
        benefits=(
            "Remove estruturas internas sem uso e aplica compactação aos objetos compatíveis.",
            "Pode facilitar o envio de documentos por canais com limite de tamanho.",
            "Mantém o resultado no formato PDF.",
            "Permite comparar o original e a nova versão antes de descartar qualquer arquivo.",
        ),
        technical_notes=(
            "Imagens acima da resolução do nível escolhido são reduzidas e regravadas; o texto continua como texto.",
            "A entrada e a saída usam o formato PDF.",
            "A redução final depende de como o documento original foi produzido.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "Não existe uma porcentagem mínima de redução garantida.",
            "No nível forte, fotos e digitalizações perdem parte dos detalhes.",
            "O resultado deve ser revisado, especialmente em PDFs com formulários, assinaturas ou recursos avançados.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Quanto o tamanho do PDF será reduzido?",
                "Não há um valor fixo. A redução depende das imagens, fontes, objetos repetidos e do nível de otimização que o arquivo já possuía.",
            ),
            (
                "Comprimir PDF apaga páginas ou textos?",
                "Não. As páginas e o texto são mantidos; só as imagens perdem resolução, conforme o nível. Ainda assim, confira o resultado antes de usar a nova versão como arquivo definitivo.",
            ),
            (
                "Por que meu PDF quase não diminuiu?",
                "Isso acontece quando o PDF já está otimizado ou tem só texto. Se ele tiver imagens, tente o nível forte.",
            ),
        ),
        related_tools=("pdf-merge", "pdf-split", "pdf-to-docx", "pdf-to-jpg", "pdf-rotate"),
        related_guides=("como-reduzir-pdf", "como-enviar-arquivo-grande-por-email"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "pdf-merge": ToolSeo(
        slug="pdf-merge",
        category="pdf",
        title="Juntar PDF Online Grátis | BoostConvert",
        description=(
            "Junte dois ou mais arquivos PDF em um único documento online e mantenha as "
            "páginas na sequência definida para o envio."
        ),
        h1="Juntar PDF Online",
        intro=(
            "Combine vários PDFs em um só arquivo para organizar documentos, capítulos, "
            "comprovantes ou anexos. A ferramenta copia as páginas de cada arquivo para um "
            "novo PDF seguindo a ordem de entrada."
        ),
        how_to=(
            HowToStep(1, "Selecione os PDFs", "Envie dois ou mais arquivos PDF compatíveis."),
            HowToStep(2, "Confira a ordem", "Organize os documentos na sequência em que devem aparecer no resultado."),
            HowToStep(3, "Junte e baixe", "Inicie o processamento e baixe o PDF combinado."),
        ),
        benefits=(
            "Reúne páginas de diferentes PDFs em um único documento.",
            "Preserva os arquivos de origem sem sobrescrevê-los.",
            "Ajuda a manter anexos relacionados em uma sequência contínua.",
            "Executa a união pelo navegador sem exigir editor de PDF instalado.",
        ),
        technical_notes=(
            "A ferramenta recebe uma coleção de arquivos PDF e produz um PDF.",
            "As páginas são inseridas integralmente no documento de saída.",
            "O resultado é salvo com limpeza e compactação das estruturas compatíveis.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "É necessário enviar pelo menos dois PDFs.",
            "A união não corrige conteúdo, orientação ou tamanhos de página diferentes.",
            "Arquivos protegidos, danificados ou incompatíveis podem impedir o processamento.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Quantos PDFs preciso enviar para juntar?",
                "A operação exige pelo menos dois arquivos PDF. O limite total aplicável aparece no fluxo de upload conforme o plano e o tamanho dos arquivos.",
            ),
            (
                "Os PDFs originais são alterados?",
                "Não. A ferramenta cria um novo PDF combinado e não altera os arquivos que permanecem no seu dispositivo.",
            ),
            (
                "Páginas com tamanhos diferentes são redimensionadas?",
                "Não necessariamente. A ferramenta combina as páginas como elas estão, então dimensões e orientações diferentes podem continuar visíveis no resultado.",
            ),
        ),
        related_tools=("pdf-split", "pdf-compress", "pdf-rotate", "pdf-to-docx", "images-to-pdf"),
        related_guides=("como-juntar-pdf", "como-reduzir-pdf", "como-assinar-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "pdf-split": ToolSeo(
        slug="pdf-split",
        category="pdf",
        title="Dividir PDF Online Grátis | BoostConvert",
        description=(
            "Separe páginas ou intervalos de um PDF online. Receba os arquivos resultantes "
            "reunidos em um pacote ZIP para download."
        ),
        h1="Dividir PDF Online",
        intro=(
            "Separe um PDF por página ou informe intervalos para criar partes específicas. "
            "Cada grupo selecionado vira um novo PDF e os resultados são entregues juntos em ZIP."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha um arquivo PDF compatível no seu dispositivo."),
            HowToStep(2, "Defina as páginas", "Informe páginas ou intervalos, ou deixe o campo vazio para separar todas as páginas."),
            HowToStep(3, "Baixe as partes", "Inicie a divisão e baixe o pacote ZIP com os PDFs gerados."),
        ),
        benefits=(
            "Permite separar páginas individuais ou intervalos personalizados.",
            "Mantém cada grupo selecionado em formato PDF.",
            "Entrega todas as partes em um único arquivo ZIP.",
            "Não modifica o PDF original armazenado no seu dispositivo.",
        ),
        technical_notes=(
            "Intervalos aceitam números de página e sequências como 1-3,5,8-10.",
            "Sem intervalos informados, cada página é salva em um PDF separado.",
            "A saída é um arquivo ZIP contendo os PDFs resultantes.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF", "ZIP"),
        limitations=(
            "Os números informados precisam existir no documento.",
            "A operação separa páginas; ela não edita nem recorta o conteúdo dentro de cada página.",
            "PDFs protegidos ou danificados podem não ser divididos.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Posso escolher apenas algumas páginas do PDF?",
                "Sim. Informe páginas individuais ou intervalos. Por exemplo, 1-3,5 cria um grupo com as páginas de 1 a 3 e outro com a página 5.",
            ),
            (
                "O que acontece se eu não informar páginas?",
                "A ferramenta separa todas as páginas, criando um PDF para cada uma, e reúne os resultados em um arquivo ZIP.",
            ),
            (
                "A divisão remove páginas do arquivo original?",
                "Não. Novos PDFs são criados a partir das páginas selecionadas; o original no seu dispositivo não é alterado.",
            ),
        ),
        related_tools=("pdf-split-size", "pdf-extract-pages", "pdf-remove-pages", "pdf-merge", "pdf-to-jpg"),
        related_guides=("como-dividir-pdf", "como-reduzir-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "pdf-remove-pages": ToolSeo(
        slug="pdf-remove-pages",
        category="pdf",
        title="Remover Páginas do PDF Online Grátis | BoostConvert",
        description=(
            "Remova páginas de um PDF online e grátis. Informe os números das páginas que quer "
            "excluir e baixe o documento só com o que interessa."
        ),
        h1="Remover Páginas do PDF Online",
        intro=(
            "Apague páginas em branco, repetidas ou que não deveriam estar no documento. "
            "Você informa os números e recebe um novo PDF com as páginas restantes, na mesma ordem."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o arquivo do qual quer tirar páginas."),
            HowToStep(2, "Informe as páginas", "Digite os números das páginas para remover, como 2 ou 4-6,9."),
            HowToStep(3, "Remova e baixe", "Inicie o processamento e baixe o PDF sem as páginas indicadas."),
        ),
        benefits=(
            "Remove uma página, várias páginas ou intervalos de uma só vez.",
            "Mantém as páginas restantes na ordem e com a qualidade original.",
            "Preserva os campos preenchíveis das páginas que ficaram.",
            "Não altera o PDF original que está no seu dispositivo.",
        ),
        technical_notes=(
            "A lista aceita números e intervalos separados por vírgula, como 1,4-6,9.",
            "A contagem segue a posição da página no arquivo, começando em 1, e não a numeração impressa na folha.",
            "A saída é um único PDF.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "Pelo menos uma página precisa permanecer no documento.",
            "A ferramenta remove páginas inteiras; ela não apaga trechos dentro de uma página.",
            "PDFs com senha precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Como remover várias páginas de uma vez?",
                "Separe os números com vírgula e use hífen para intervalos. Por exemplo, 2,5-7 remove as páginas 2, 5, 6 e 7.",
            ),
            (
                "O PDF perde qualidade ao remover páginas?",
                "Não. As páginas que ficam são mantidas como estavam, sem recompressão das imagens.",
            ),
            (
                "O arquivo original é alterado?",
                "Não. A ferramenta cria um novo PDF e o original continua igual no seu dispositivo.",
            ),
        ),
        related_tools=("pdf-organize", "pdf-split", "pdf-merge", "pdf-compress", "pdf-rotate"),
        related_guides=("como-dividir-pdf", "como-juntar-pdf"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "pdf-compress-target": ToolSeo(
        slug="pdf-compress-target",
        category="pdf",
        title="Comprimir PDF até 5, 2 ou 1 MB Online | BoostConvert",
        description=(
            "Comprima um PDF até o tamanho que você precisa, como 5 MB ou 1,5 MB. Informe o limite "
            "e baixe o arquivo com a menor perda de qualidade possível."
        ),
        h1="Comprimir PDF até X MB Online",
        intro=(
            "O site só aceita PDF de até 5 MB? Digite o limite e receba um arquivo que cabe nele. "
            "A ferramenta reduz as imagens aos poucos e para assim que o PDF chega ao tamanho pedido."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o arquivo que está grande demais."),
            HowToStep(2, "Informe o tamanho máximo", "Digite o limite em MB, como 5 ou 1,5."),
            HowToStep(3, "Comprima e baixe", "Inicie o processamento, baixe o PDF e confira as páginas."),
        ),
        benefits=(
            "Você escolhe o tamanho máximo em MB, sem precisar testar vários níveis de compressão.",
            "Tenta primeiro reduzir sem perder qualidade e só mexe nas imagens se for necessário.",
            "O texto do PDF continua como texto, que pode ser selecionado e pesquisado.",
            "Se o arquivo já couber no limite, ele é devolvido exatamente como foi enviado.",
        ),
        technical_notes=(
            "O tamanho do resultado é medido antes da entrega e fica igual ou abaixo do limite informado.",
            "Cada MB é contado como 1.000.000 de bytes, a conta mais rigorosa usada pelos sites.",
            "O limite pode ir de 0,1 MB a 500 MB e aceita vírgula, como 1,5.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "Nem todo PDF chega a qualquer tamanho: a compressão para antes de prejudicar a leitura "
            "e a ferramenta informa o menor tamanho possível.",
            "PDFs só com texto ou digitalizados em preto e branco puro costumam diminuir pouco.",
            "Um PDF com assinatura digital perde a validade da assinatura ao ser comprimido. Comprima antes de assinar.",
            "PDFs com senha precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Como deixar um PDF com menos de 5 MB?",
                "Envie o arquivo, digite 5 no tamanho máximo e inicie. O PDF baixado terá 5 MB ou menos. "
                "Se isso não for possível, a ferramenta avisa e mostra o menor tamanho a que chegou.",
            ),
            (
                "O PDF perde qualidade?",
                "Só se for preciso. As imagens e páginas digitalizadas podem perder detalhes, e quanto menor "
                "o limite, maior a perda. O texto digitado não muda.",
            ),
            (
                "O que fazer se o PDF não couber no limite?",
                "Divida o documento em partes menores ou remova as páginas que não precisa enviar. "
                "Depois, comprima cada parte se ainda for necessário.",
            ),
        ),
        related_tools=("pdf-split-size", "pdf-compress", "pdf-remove-pages", "pdf-merge", "pdf-ocr"),
        related_guides=("como-reduzir-pdf", "como-enviar-arquivo-grande-por-email"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "pdf-extract-pages": ToolSeo(
        slug="pdf-extract-pages",
        category="pdf",
        title="Extrair Páginas do PDF Online Grátis | BoostConvert",
        description=(
            "Extraia páginas de um PDF online e grátis. Digite os números das páginas que quer "
            "guardar e baixe um único PDF só com elas."
        ),
        h1="Extrair Páginas do PDF Online",
        intro=(
            "Separe só as páginas que interessam de um documento grande. Você digita os números "
            "e recebe um único PDF com essas páginas, na ordem em que digitou."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o arquivo do qual quer tirar uma cópia de algumas páginas."),
            HowToStep(2, "Informe as páginas", "Digite os números das páginas que quer guardar, como 1-3,7."),
            HowToStep(3, "Extraia e baixe", "Inicie o processamento e baixe o PDF só com as páginas escolhidas."),
        ),
        benefits=(
            "Junta todas as páginas escolhidas em um único PDF, sem precisar abrir um ZIP.",
            "Respeita a ordem digitada: 7,1-3 coloca a página 7 na frente.",
            "Mantém os campos preenchíveis e os marcadores das páginas escolhidas.",
            "Não leva para o novo arquivo o conteúdo das páginas que ficaram de fora.",
        ),
        technical_notes=(
            "A lista aceita números e intervalos separados por vírgula, como 1-3,7. Um intervalo invertido, como 5-3, sai na ordem 5, 4, 3.",
            "A contagem segue a posição da página no arquivo, começando em 1, e não a numeração impressa na folha.",
            "Uma página digitada mais de uma vez aparece só uma vez no resultado.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "Links para páginas que ficaram de fora deixam de funcionar.",
            "Arquivos anexados dentro do PDF e as marcações de acessibilidade para leitores de tela não vão para o novo arquivo.",
            "PDFs com senha precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Como extrair várias páginas de uma vez?",
                "Separe os números com vírgula e use hífen para intervalos. Por exemplo, 1-3,7 gera um PDF com as páginas 1, 2, 3 e 7.",
            ),
            (
                "Qual a diferença entre extrair páginas e dividir o PDF?",
                "Extrair gera um único PDF com as páginas que você escolheu. Dividir gera vários PDFs separados, reunidos em um arquivo ZIP.",
            ),
            (
                "O arquivo original é alterado?",
                "Não. A ferramenta cria um novo PDF e o original continua completo no seu dispositivo.",
            ),
        ),
        related_tools=("pdf-remove-pages", "pdf-split", "pdf-organize", "pdf-merge", "pdf-compress"),
        related_guides=("como-dividir-pdf", "como-juntar-pdf"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "pdf-number-pages": ToolSeo(
        slug="pdf-number-pages",
        category="pdf",
        title="Numerar Páginas do PDF Online Grátis | BoostConvert",
        description=(
            "Coloque números nas páginas do PDF online e grátis. Escolha o formato, como 1 de 10 "
            "ou Fls. 1, o canto da folha e o número inicial."
        ),
        h1="Numerar Páginas do PDF Online",
        intro=(
            "Coloque a numeração em todas as páginas do documento ou só nas que você escolher. "
            "Você define como o número aparece, em que canto da folha ele fica e por qual número começar."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o arquivo que vai receber a numeração."),
            HowToStep(
                2,
                "Escolha a numeração",
                "Defina o formato, a posição e o número inicial. Para numerar só algumas páginas, informe quais.",
            ),
            HowToStep(3, "Numere e baixe", "Inicie o processamento e baixe o PDF com as páginas numeradas."),
        ),
        benefits=(
            "Quatro formatos: 1, 1 de 10, Página 1 e Fls. 1.",
            "Seis posições: no alto ou no rodapé, à esquerda, no centro ou à direita.",
            "Começa pelo número que você quiser, útil para continuar a contagem de outro arquivo.",
            "O número fica de pé e no canto certo mesmo em páginas deitadas ou giradas.",
        ),
        technical_notes=(
            "Para numerar só algumas páginas, use números e intervalos separados por vírgula, como 2-10,12.",
            "Páginas fora da lista ficam sem número e não entram na contagem.",
            "No formato 1 de 10, o total é o último número usado na numeração.",
            "O tamanho do número acompanha o tamanho da página, e um fundo claro discreto ajuda a leitura sobre fotos.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "A ferramenta não apaga números que já existam na página. Se o canto já tiver algo, mude a posição.",
            "Numerar muda o arquivo e invalida assinaturas digitais já feitas. Numere antes de assinar.",
            "PDFs com senha precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Como deixar a capa sem número?",
                "Informe as páginas a partir da segunda. Em um PDF de 10 páginas, digite 2-10: "
                "a capa fica sem número e a página seguinte recebe o número inicial.",
            ),
            (
                "Posso começar a numeração por outro número?",
                "Sim. Preencha o número inicial. Se o arquivo anterior terminou na folha 57, comece este em 58.",
            ),
            (
                "O texto do PDF continua selecionável?",
                "Sim. O número é escrito por cima da página, e o texto que já era selecionável continua assim.",
            ),
        ),
        related_tools=("pdf-merge", "pdf-remove-pages", "pdf-organize", "pdf-watermark", "pdf-split"),
        related_guides=("como-juntar-pdf", "como-assinar-pdf"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "pdf-redact": ToolSeo(
        slug="pdf-redact",
        category="pdf",
        title="Esconder Dados do PDF: Tarja Preta em CPF e Nome | BoostConvert",
        description=(
            "Esconda nomes, endereços, CPF e CNPJ em PDF com tarja preta (a faixa preta dos documentos). "
            "O texto é apagado de verdade."
        ),
        h1="Esconder Dados do PDF com Tarja Preta",
        intro=(
            "Esconda nomes, endereços, CPF, CNPJ e contatos antes de publicar ou enviar um documento. "
            "A ferramenta procura os dados no PDF inteiro, apaga o texto e coloca uma faixa preta no lugar. Isso se chama tarjar."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o documento que tem dados para esconder."),
            HowToStep(
                2,
                "Diga o que esconder",
                "Digite nomes e endereços separados por ponto e vírgula e escolha se quer esconder também CPF, CNPJ e contatos.",
            ),
            HowToStep(3, "Baixe e confira", "Baixe o PDF com as faixas pretas e leia todas as páginas antes de publicar."),
        ),
        benefits=(
            "Apaga o texto do arquivo: não dá para copiar nem buscar o que está sob a tarja.",
            "Encontra CPF e CNPJ sozinho, com ou sem pontos e traços.",
            "Acha o nome mesmo com maiúsculas, sem acento ou quebrado entre duas linhas.",
            "Limpa também comentários, anexos, marcadores e dados do autor guardados no PDF.",
        ),
        technical_notes=(
            "Os termos são separados por ponto e vírgula, como Maria da Silva; Rua das Flores, 10, até 500 caracteres.",
            "A opção completa procura CPF, CNPJ, e-mail, telefone brasileiro e CEP.",
            "Campos de formulário e comentários visíveis viram parte fixa da página, e os anexos são removidos.",
            "Depois de esconder os dados, a ferramenta procura os dados de novo e não entrega o arquivo se ainda achar algum.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "Confira todas as páginas antes de publicar: nome abreviado, apelido ou escrito de outro jeito não é encontrado.",
            "Texto dentro de fotos, carimbos, logotipos e assinaturas em imagem não é lido nem escondido.",
            "Páginas escaneadas precisam passar antes pelo OCR: PDF pesquisável, e uma palavra lida errado pelo OCR pode ficar sem tarja.",
            "Se um dos termos digitados não existir no texto, o PDF não é gerado, para você corrigir a escrita.",
            "PDFs com senha precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Dá para tirar a tarja e ver o que estava embaixo?",
                "Não no arquivo baixado. O texto encontrado é apagado do PDF, e o trecho da imagem que fica sob a tarja também. O tamanho da tarja ainda mostra mais ou menos o comprimento do que foi apagado, e o PDF original no seu dispositivo continua com os dados.",
            ),
            (
                "Como esconder vários nomes de uma vez?",
                "Separe com ponto e vírgula, por exemplo: Maria da Silva; João Souza; Rua das Flores, 10. Escreva cada nome como aparece no documento e inclua também as formas abreviadas.",
            ),
            (
                "Posso esconder dados de um documento escaneado?",
                "Pode, depois de passar pelo OCR: PDF pesquisável. Confira página por página, porque o OCR pode ler uma palavra errado e ela ficar sem tarja.",
            ),
        ),
        related_tools=("pdf-ocr", "pdf-remove-pages", "pdf-protect", "pdf-watermark", "pdf-to-pdfa"),
        related_guides=("como-assinar-pdf", "como-reduzir-pdf"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "pdf-sign": ToolSeo(
        slug="pdf-sign",
        category="pdf",
        title="Assinar PDF Online com sua Assinatura | BoostConvert",
        description=(
            "Coloque a imagem da sua assinatura no PDF online e grátis. Desenhe com o dedo ou envie "
            "uma foto, escolha o lugar na página e baixe."
        ),
        h1="Assinar PDF Online",
        intro=(
            "Desenhe sua assinatura ou envie uma foto dela e coloque no lugar certo da página. "
            "A ferramenta adiciona a imagem da assinatura; ela não faz assinatura digital com certificado."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o documento que vai receber a sua assinatura."),
            HowToStep(2, "Faça a assinatura", "Desenhe com o mouse ou o dedo, ou envie uma foto da assinatura em papel branco."),
            HowToStep(3, "Posicione e baixe", "Escolha a página, arraste a assinatura até o lugar certo e baixe o PDF."),
        ),
        benefits=(
            "Mostra a página do documento para você ver onde a assinatura vai ficar.",
            "Funciona com mouse e com o dedo, no computador e no celular.",
            "Retira o fundo branco da foto da assinatura.",
            "Mantém o texto, os campos preenchíveis e a qualidade do PDF original.",
        ),
        technical_notes=(
            "A assinatura entra como imagem com fundo transparente, em uma página por vez.",
            "A imagem enviada pode ser PNG ou JPG.",
            "Com vários PDFs no mesmo envio, a mesma página e a mesma posição valem para todos.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "Não é assinatura digital com certificado ICP-Brasil nem a assinatura eletrônica do gov.br. "
            "Confirme com quem pediu o documento qual tipo de assinatura é aceito.",
            "Se o PDF já tem uma assinatura digital, colocar a imagem altera o arquivo e invalida aquela assinatura.",
            "PDFs com senha precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Esta assinatura é uma assinatura digital?",
                "Não. A ferramenta coloca a imagem da sua assinatura na página. Para assinar com certificado, use um "
                "assinador ICP-Brasil; para a assinatura eletrônica gratuita do governo, use o gov.br.",
            ),
            (
                "Posso usar uma foto da minha assinatura?",
                "Sim. Assine em um papel branco, tire uma foto bem iluminada e envie em PNG ou JPG. O fundo branco é retirado.",
            ),
            (
                "Como assinar mais de uma página?",
                "Cada envio assina uma página. Para assinar outra, envie de novo o PDF que você baixou e escolha a próxima página.",
            ),
        ),
        related_tools=("pdf-edit", "pdf-watermark", "pdf-protect", "pdf-merge", "docx-to-pdf"),
        related_guides=("como-assinar-pdf", "como-juntar-pdf"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "pdf-split-size": ToolSeo(
        slug="pdf-split-size",
        category="pdf",
        title="Dividir PDF por Tamanho em MB | BoostConvert",
        description=(
            "Divida um PDF grande em partes de até 5 MB ou do tamanho que você escolher. "
            "Online, sem instalar nada e com as páginas na ordem original."
        ),
        h1="Dividir PDF por Tamanho Online",
        intro=(
            "Seu PDF é grande demais para o sistema onde precisa enviar? Informe o tamanho máximo em MB e receba "
            "o documento dividido em partes que respeitam esse limite, numeradas e na ordem certa."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o arquivo grande que precisa dividir."),
            HowToStep(2, "Informe o tamanho máximo", "Digite o limite de cada parte em MB, como 5 ou 1,5."),
            HowToStep(3, "Divida e baixe", "Inicie a divisão e baixe o ZIP com as partes numeradas."),
        ),
        benefits=(
            "Confere o tamanho final de cada parte para que nenhuma passe do limite informado.",
            "Mantém todas as páginas, na ordem original, sem repetir nenhuma.",
            "Aproveita bem cada parte para não criar arquivos demais.",
            "Não reduz a qualidade das imagens nem altera o PDF original no seu dispositivo.",
        ),
        technical_notes=(
            "O limite aceita valores de 0,1 a 500 MB, com vírgula ou ponto. Sem valor informado, usa 5 MB.",
            "Cada MB é contado como 1.000.000 bytes, a medida menor, para caber também em sistemas que contam assim.",
            "As partes saem em um ZIP com o nome do arquivo original: Contrato_parte_01.pdf, Contrato_parte_02.pdf e assim por diante.",
            "Os marcadores do PDF acompanham as páginas para onde apontam.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF", "ZIP"),
        limitations=(
            "Uma página que sozinha passa do limite não pode ser dividida; nesse caso, comprima o PDF antes.",
            "Assinaturas digitais do PDF original perdem a validade nas partes. Divida primeiro e assine depois.",
            "Links que levam a páginas de outra parte deixam de funcionar.",
            "PDFs com senha precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Como dividir um PDF em partes de até 5 MB?",
                "Selecione o arquivo, digite 5 no tamanho máximo e inicie. Você recebe um ZIP com as partes, cada uma com até 5 MB.",
            ),
            (
                "Qual limite devo informar para enviar a um tribunal?",
                "Consulte o limite no próprio sistema onde vai enviar, pois ele varia. Depois, digite esse valor em MB na ferramenta.",
            ),
            (
                "O que fazer se uma página sozinha passar do limite?",
                "A ferramenta avisa qual é a página. Use Comprimir PDF para reduzir o arquivo e depois divida de novo.",
            ),
        ),
        related_tools=("pdf-compress-target", "pdf-split", "pdf-extract-pages", "pdf-remove-pages", "pdf-merge"),
        related_guides=("como-dividir-pdf", "como-reduzir-pdf"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "pdf-to-pdfa": ToolSeo(
        slug="pdf-to-pdfa",
        category="pdf",
        title="Converter PDF para PDF/A Online | BoostConvert",
        description=(
            "Converta PDF para PDF/A online, o formato feito para guardar documentos por muitos anos. "
            "Escolha PDF/A-2b ou PDF/A-1b e baixe o arquivo."
        ),
        h1="Converter PDF para PDF/A Online",
        intro=(
            "PDF/A é um tipo de PDF feito para arquivamento: as fontes e as cores ficam dentro do próprio arquivo, "
            "para ele abrir igual daqui a muitos anos. Envie um PDF comum e baixe a versão em PDF/A."
        ),
        how_to=(
            HowToStep(1, "Selecione o PDF", "Escolha o documento que quer guardar ou enviar em PDF/A."),
            HowToStep(2, "Escolha o tipo", "Use PDF/A-2b na maioria dos casos. PDF/A-1b só se pedirem esse tipo."),
            HowToStep(3, "Converta e baixe", "Inicie a conversão, baixe o arquivo e confira antes de enviar."),
        ),
        benefits=(
            "Coloca dentro do arquivo as fontes que faltavam, ou fontes equivalentes.",
            "Mantém o tamanho das páginas, os marcadores e os links para sites e páginas.",
            "Preserva o título e o autor do documento, com acentos.",
            "Avisa quando o PDF não pode ser convertido, em vez de entregar um arquivo comum.",
        ),
        technical_notes=(
            "A saída pode ser PDF/A-2b, o padrão da ferramenta, ou PDF/A-1b.",
            "As cores em CMYK são convertidas para RGB, e o perfil de cor sRGB é incluído no arquivo.",
            "A ferramenta confere a identificação PDF/A, o perfil de cor e as páginas antes de liberar o download.",
        ),
        accepted_formats=("PDF",),
        output_formats=("PDF",),
        limitations=(
            "Assinaturas digitais perdem a validade. Converta primeiro e assine depois.",
            "Formulários e comentários viram parte fixa da página e não podem mais ser editados.",
            "Anexos, vídeos, scripts e senhas de permissão são removidos.",
            "No PDF/A-1b, páginas com transparência viram imagem e perdem o texto selecionável. "
            "No PDF/A-2b, o texto continua selecionável.",
            "Páginas escaneadas continuam sendo imagens. Para pesquisar o texto, faça o OCR antes.",
            "Algumas imagens podem ser comprimidas de novo, com pequena perda de qualidade.",
            "PDFs com fontes raras ou com defeito podem não passar em validadores. Se o órgão exigir PDF/A, "
            "confira o arquivo no validador dele.",
            "PDFs com senha para abrir precisam ser desbloqueados antes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Qual tipo escolher, PDF/A-1b ou PDF/A-2b?",
                "Se ninguém pediu um tipo específico, use PDF/A-2b: ele aceita transparência e mantém o texto "
                "selecionável. Use PDF/A-1b quando o sistema ou o órgão pedir esse tipo.",
            ),
            (
                "Posso converter um PDF já assinado digitalmente?",
                "Pode, mas a assinatura digital perde a validade, porque o arquivo é refeito. Guarde o original e "
                "assine de novo depois da conversão.",
            ),
            (
                "O tribunal vai aceitar o arquivo?",
                "Cada sistema tem as próprias regras de tipo, tamanho e assinatura, então não há como garantir. "
                "Confira as exigências do sistema e abra o arquivo antes de protocolar.",
            ),
        ),
        related_tools=("pdf-split-size", "pdf-compress-target", "pdf-merge", "pdf-ocr", "docx-to-pdf"),
        related_guides=("como-reduzir-pdf", "como-assinar-pdf"),
        updated_at=date(2026, 12, 27),
        status="indexable",
    ),
    "nfe-xml-to-xlsx": ToolSeo(
        slug="nfe-xml-to-xlsx",
        category="documents",
        title="Converter XML de NF-e para Excel Online | BoostConvert",
        description=(
            "Converta XML de NF-e e NFC-e para Excel online. Envie várias notas ou um ZIP e baixe uma "
            "planilha com notas, produtos e impostos."
        ),
        h1="Converter XML de Nota Fiscal para Excel",
        intro=(
            "Envie os XML das suas notas fiscais, soltos ou em um ZIP, e baixe uma única planilha do Excel. "
            "Uma aba traz uma linha por nota e a outra traz uma linha por produto, com NCM, CFOP e impostos."
        ),
        how_to=(
            HowToStep(1, "Selecione os XML", "Escolha os arquivos XML das notas ou um ZIP com todos eles."),
            HowToStep(2, "Converta", "Inicie a conversão e aguarde a planilha ficar pronta."),
            HowToStep(3, "Confira e baixe", "Abra no Excel e veja as abas Notas, Itens e, se houver, Não lidos."),
        ),
        benefits=(
            "Junta muitas notas em uma planilha só.",
            "Separa os produtos, com quantidade, valor, NCM, CFOP e impostos.",
            "Marca como cancelada a nota que veio com o XML de cancelamento.",
            "Conta uma vez só a nota repetida e mostra quais arquivos não foram lidos.",
        ),
        technical_notes=(
            "Lê NF-e, modelo 55, e NFC-e, modelo 65.",
            "Traz ICMS, ICMS ST, IPI, PIS, COFINS, IBS e CBS quando estão na nota.",
            "Datas e valores saem como data e número, prontos para filtrar e somar.",
        ),
        accepted_formats=("XML", "ZIP"),
        output_formats=("XLSX",),
        limitations=(
            "CT-e, NFS-e, MDF-e e CF-e SAT não entram na planilha.",
            "A ferramenta não consulta a SEFAZ: a situação vem só dos arquivos enviados.",
            "Lê o XML, e não o DANFE em PDF.",
            "Notas canceladas continuam na planilha. Filtre pela coluna Situação antes de somar.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Posso enviar um ZIP com as notas do mês?",
                "Sim. O ZIP pode ter pastas dentro. Só não coloque um ZIP dentro de outro.",
            ),
            (
                "A planilha mostra notas canceladas?",
                "Sim, quando você envia também o XML do cancelamento ou quando o protocolo da nota já indica isso.",
            ),
            (
                "Por que um arquivo apareceu em Não lidos?",
                "Ele pode ser outro documento, como CT-e ou carta de correção, ou estar corrompido. O motivo "
                "aparece ao lado do nome.",
            ),
        ),
        related_tools=("xlsx-to-csv", "pdf-to-xlsx", "csv-to-xlsx", "files-to-zip"),
        related_guides=(),
        updated_at=date(2027, 1, 1),
        status="indexable",
    ),
    "pdf-court-filing": ToolSeo(
        slug="pdf-court-filing",
        category="pdf",
        title="Preparar Documentos para o Tribunal | BoostConvert",
        description=(
            "Envie PDF, Word e fotos e receba tudo pronto para protocolar: texto pesquisável, PDF/A, "
            "nomes em ordem e cada arquivo dentro do limite de tamanho."
        ),
        h1="Preparar Documentos para o Tribunal",
        intro=(
            "Junte a petição, a procuração e as provas do jeito que estão: PDF, Word, foto ou escaneado. "
            "Diga o limite de tamanho do sistema e baixe um ZIP com os arquivos prontos e em ordem."
        ),
        how_to=(
            HowToStep(1, "Envie os documentos", "Coloque os arquivos na ordem em que vão entrar no processo."),
            HowToStep(2, "Diga o limite em MB", "Use o limite que aparece na tela de envio do tribunal."),
            HowToStep(3, "Baixe e confira", "Abra o ZIP, leia a conferência e revise os arquivos antes de protocolar."),
        ),
        benefits=(
            "Transforma Word e fotos em PDF e reconhece o texto das páginas escaneadas.",
            "Comprime só quando precisa e divide em partes quando o arquivo ainda passa do limite.",
            "Dá nomes em ordem e sem acentos, como 01_Procuracao.pdf.",
            "Traz uma conferência com o tamanho de cada arquivo e os avisos.",
        ),
        technical_notes=(
            "A saída é PDF/A-2b, ou PDF comum se você preferir.",
            "O OCR lê português e só trabalha nas páginas que ainda não têm texto.",
            "A numeração opcional segue em sequência de um documento para o outro, como Fls. 1, 2 e 3.",
        ),
        accepted_formats=("PDF", "DOC", "DOCX", "ODT", "JPG", "PNG", "HEIC", "WebP"),
        output_formats=("ZIP",),
        limitations=(
            "Cada tribunal tem as próprias regras. Confira o limite e os formatos no sistema em que vai protocolar.",
            "PDFs já assinados digitalmente não são alterados, para a assinatura continuar valendo.",
            "Assine os documentos depois de preparar, no sistema do tribunal ou no seu assinador.",
            "PDFs com senha para abrir precisam ser desbloqueados antes.",
            "O texto de fotos tremidas ou escritas à mão pode não ser reconhecido.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Qual limite de tamanho devo usar?",
                "O que aparece na tela de envio do sistema. Ele muda de um tribunal para outro e também pelo tipo "
                "de documento.",
            ),
            (
                "O tribunal vai aceitar os arquivos?",
                "A ferramenta cuida de formato, tamanho e nome, mas não há como garantir o aceite. Abra os arquivos "
                "e confira as exigências do sistema antes de protocolar.",
            ),
            (
                "O que acontece com um PDF que já está assinado?",
                "Ele entra no ZIP exatamente como foi enviado. Se passar do limite, a conferência avisa.",
            ),
        ),
        related_tools=("pdf-to-pdfa", "pdf-split-size", "pdf-compress-target", "pdf-ocr", "pdf-number-pages"),
        related_guides=("como-reduzir-pdf", "como-assinar-pdf"),
        updated_at=date(2027, 1, 1),
        status="indexable",
    ),
    "pdf-to-jpg": ToolSeo(
        slug="pdf-to-jpg",
        category="pdf",
        title="Converter PDF para JPG Online Grátis | BoostConvert",
        description=(
            "Converta cada página de um PDF em uma imagem JPG online e grátis. Baixe todas as "
            "páginas juntas em um arquivo ZIP, prontas para enviar ou postar."
        ),
        h1="Converter PDF para JPG Online",
        intro=(
            "Renderize as páginas de um PDF como imagens JPG para visualizar, inserir ou "
            "compartilhar o conteúdo em aplicativos que trabalham com imagens. Cada página "
            "gera um JPG separado."
        ),
        how_to=_steps(
            "Escolha o arquivo PDF que contém as páginas a transformar.",
            "Baixe o ZIP e extraia as imagens JPG numeradas por página.",
        ),
        benefits=(
            "Gera uma imagem JPG para cada página do documento.",
            "Mantém a sequência das páginas nos nomes dos arquivos.",
            "Agrupa todas as imagens em um único pacote ZIP.",
            "Facilita o uso visual de páginas em programas sem suporte a PDF.",
        ),
        technical_notes=(
            "As páginas são renderizadas em pixels antes de serem codificadas como JPEG.",
            "A saída contém arquivos JPG nomeados pela ordem das páginas.",
            "O download final usa ZIP quando o PDF possui uma ou mais páginas.",
        ),
        accepted_formats=("PDF",),
        output_formats=("JPG", "ZIP"),
        limitations=(
            "Texto e elementos vetoriais deixam de ser editáveis e passam a fazer parte da imagem.",
            "A nitidez depende da renderização e das dimensões da página original.",
            "JPEG não oferece transparência e usa compressão com perdas.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "O PDF inteiro vira uma única imagem?",
                "Não. Cada página é convertida em um JPG separado, e as imagens são reunidas em um arquivo ZIP.",
            ),
            (
                "O texto continuará selecionável no JPG?",
                "Não. O conteúdo da página é renderizado como imagem; para reaproveitar texto, use uma conversão apropriada para DOCX ou TXT.",
            ),
            (
                "Por que recebo um arquivo ZIP?",
                "O ZIP permite entregar todas as imagens de página em um único download e preservar a numeração dos arquivos.",
            ),
        ),
        related_tools=("pdf-to-png", "pdf-to-docx", "pdf-split", "pdf-compress", "jpg-to-png"),
        related_guides=("como-converter-pdf-para-word", "como-reduzir-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "jpg-to-png": ToolSeo(
        slug="jpg-to-png",
        category="images",
        title="Converter JPG para PNG Online Grátis | BoostConvert",
        description=(
            "Converta imagens JPG ou JPEG para PNG online. A conversão muda o formato, mas "
            "não recupera detalhes já perdidos nem cria transparência automaticamente."
        ),
        h1="Converter JPG para PNG Online",
        intro=(
            "Transforme uma imagem JPG em PNG para usar um formato sem perdas em edições e "
            "aplicativos compatíveis. Os pixels visíveis do JPG são mantidos, inclusive "
            "eventuais artefatos que já existiam na imagem de origem."
        ),
        how_to=_steps(
            "Selecione uma imagem com extensão JPG ou JPEG.",
            "Baixe o arquivo PNG e confira dimensões e cores no aplicativo de destino.",
        ),
        benefits=(
            "Gera um PNG a partir dos pixels decodificados do JPG.",
            "Evita uma nova etapa de compressão JPEG no arquivo de saída.",
            "Amplia a compatibilidade com fluxos que exigem PNG.",
            "Funciona no navegador sem instalar editor de imagens.",
        ),
        technical_notes=(
            "JPG/JPEG usa compressão com perdas; PNG usa compactação sem perdas.",
            "A conversão não vetoriza a imagem nem aumenta sua resolução real.",
            "Um JPG não contém canal alfa, portanto o PNG gerado não ganha fundo transparente automaticamente.",
        ),
        accepted_formats=("JPG", "JPEG"),
        output_formats=("PNG",),
        limitations=(
            "Converter para PNG não recupera qualidade perdida na criação do JPG.",
            "O PNG pode ficar maior que o JPG, especialmente em fotografias.",
            "Metadados específicos do arquivo original podem não aparecer na saída.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Converter JPG para PNG perde qualidade?",
                "O PNG é salvo sem uma nova compressão com perdas, mas só pode preservar os pixels que já existem no JPG; detalhes anteriormente descartados não são recuperados.",
            ),
            (
                "O fundo fica transparente depois da conversão?",
                "Não automaticamente. JPG não armazena transparência, então é necessário remover o fundo em uma ferramenta de edição se você precisar de canal alfa.",
            ),
            (
                "Por que o PNG pode ficar maior?",
                "Fotografias costumam compactar melhor em JPEG. Como PNG usa outra estratégia e preserva os pixels sem perdas, o arquivo pode ocupar mais espaço.",
            ),
        ),
        related_tools=("png-to-jpg", "jpg-to-webp", "png-to-webp", "webp-to-png", "jpg-to-pdf"),
        related_guides=("jpg-vs-png-vs-webp", "como-transformar-jpg-em-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "png-to-jpg": ToolSeo(
        slug="png-to-jpg",
        category="images",
        title="Converter PNG para JPG Online Grátis | BoostConvert",
        description=(
            "Converta PNG para JPG online e escolha a qualidade disponível. Áreas transparentes "
            "são aplicadas sobre fundo branco porque JPEG não aceita canal alfa."
        ),
        h1="Converter PNG para JPG Online",
        intro=(
            "Transforme uma imagem PNG em JPG para maior compatibilidade com aplicativos e "
            "fluxos voltados a fotografias. Como JPEG não suporta transparência, pixels "
            "transparentes são compostos sobre branco no resultado."
        ),
        how_to=_steps(
            "Escolha uma imagem PNG no seu dispositivo.",
            "Baixe o JPG e confira principalmente áreas que eram transparentes.",
        ),
        benefits=(
            "Cria um JPG amplamente aceito por visualizadores e serviços.",
            "Oferece opções de qualidade JPEG no fluxo da ferramenta.",
            "Pode produzir arquivos menores para conteúdo fotográfico.",
            "Converte automaticamente a imagem para o espaço de cor compatível com JPEG.",
        ),
        technical_notes=(
            "A saída JPEG usa compressão com perdas e não suporta transparência.",
            "O canal alfa, quando existe, é composto sobre um fundo branco.",
            "A ferramenta preserva o perfil ICC quando ele está disponível para o processamento.",
        ),
        accepted_formats=("PNG",),
        output_formats=("JPG",),
        limitations=(
            "Transparência é substituída por fundo branco.",
            "Linhas, textos e gráficos podem apresentar artefatos de compressão JPEG.",
            "A conversão não aumenta resolução nem recupera detalhes ausentes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "O que acontece com a transparência do PNG?",
                "Como JPG não tem canal alfa, as áreas transparentes são compostas sobre um fundo branco.",
            ),
            (
                "Converter PNG para JPG sempre deixa o arquivo menor?",
                "Não. Fotografias frequentemente ficam menores, mas o resultado depende das dimensões, cores, conteúdo e qualidade escolhida.",
            ),
            (
                "JPG é indicado para logos e textos?",
                "Nem sempre. A compressão JPEG pode criar artefatos em bordas nítidas; para logos, interfaces e transparência, PNG pode ser mais adequado.",
            ),
        ),
        related_tools=("jpg-to-png", "png-to-webp", "jpg-to-webp", "webp-to-jpg", "images-to-pdf"),
        related_guides=("jpg-vs-png-vs-webp", "como-transformar-jpg-em-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "jpg-to-webp": ToolSeo(
        slug="jpg-to-webp",
        category="images",
        title="Converter JPG para WebP Online Grátis | BoostConvert",
        description=(
            "Converta JPG para WebP online. A saída é codificada em WebP sem perdas a partir "
            "dos pixels do JPG, sem recuperar detalhes já descartados na origem."
        ),
        h1="Converter JPG para WebP Online",
        intro=(
            "Transforme imagens JPG em WebP para usar um formato moderno em navegadores e "
            "aplicativos compatíveis. O BoostConvert gera WebP sem perdas a partir da imagem "
            "decodificada; por isso, o tamanho final não é necessariamente menor."
        ),
        how_to=_steps(
            "Selecione uma imagem JPG ou JPEG.",
            "Baixe o WebP e valide sua abertura no navegador ou aplicativo em que será usado.",
        ),
        benefits=(
            "Gera WebP com codificação sem perdas a partir dos pixels de origem.",
            "Mantém as dimensões da imagem durante a troca de formato.",
            "Preserva o perfil ICC quando ele está disponível para o processamento.",
            "Atende páginas e fluxos que aceitam o formato WebP.",
        ),
        technical_notes=(
            "O JPG é decodificado e salvo como WebP lossless.",
            "A conversão não adiciona transparência a uma imagem JPG.",
            "O ganho de tamanho varia porque a saída prioriza preservação dos pixels decodificados.",
        ),
        accepted_formats=("JPG", "JPEG"),
        output_formats=("WEBP",),
        limitations=(
            "O arquivo WebP pode não ficar menor que o JPG original.",
            "Detalhes perdidos na compressão JPEG não são recuperados.",
            "Programas antigos podem não oferecer suporte completo ao WebP.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "O WebP gerado usa compressão com perdas?",
                "Nesta ferramenta, a imagem decodificada do JPG é salva como WebP sem perdas. Isso evita nova perda, mas não restaura detalhes já ausentes no JPG.",
            ),
            (
                "Converter JPG para WebP sempre reduz o tamanho?",
                "Não. Como a saída é WebP sem perdas, o resultado depende do conteúdo e pode até ficar maior que um JPG já bem compactado.",
            ),
            (
                "WebP funciona em qualquer aplicativo?",
                "O suporte é amplo em navegadores modernos, mas alguns aplicativos antigos podem exigir JPG ou PNG.",
            ),
        ),
        related_tools=("jpg-to-png", "png-to-webp", "webp-to-jpg", "webp-to-png", "png-to-jpg"),
        related_guides=("jpg-vs-png-vs-webp",),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "webp-to-jpg": ToolSeo(
        slug="webp-to-jpg",
        category="images",
        title="Converter WebP para JPG Online Grátis | BoostConvert",
        description=(
            "Converta imagens WebP para JPG online e escolha a qualidade JPEG. Crie uma "
            "saída compatível com aplicativos e formulários que ainda não aceitam WebP."
        ),
        h1="Converter WebP para JPG Online",
        intro=(
            "Transforme uma imagem WebP em JPG quando o programa, formulário ou dispositivo "
            "de destino não aceitar o formato original. A ferramenta gera uma nova imagem e "
            "mantém o arquivo WebP original inalterado."
        ),
        how_to=_steps(
            "Selecione uma imagem com extensão WebP.",
            "Baixe o JPG e confira cores, fundo e nível de detalhe antes de compartilhar.",
        ),
        benefits=(
            "Cria uma imagem JPG aceita por uma ampla variedade de aplicativos.",
            "Mantém as dimensões visuais durante a troca de formato.",
            "Permite escolher a qualidade JPEG disponível na ferramenta.",
            "Preserva o perfil de cores quando ele está disponível para o processamento.",
        ),
        technical_notes=(
            "A imagem WebP é decodificada e salva como JPEG.",
            "JPG não oferece transparência e usa compressão com perdas.",
            "Áreas transparentes são compostas sobre um fundo sólido na saída.",
        ),
        accepted_formats=("WEBP",),
        output_formats=("JPG",),
        limitations=(
            "Animações WebP não podem ser representadas em uma única imagem JPG.",
            "Transparência não existe no formato JPG e será substituída por um fundo sólido.",
            "A conversão não aumenta a resolução nem recupera detalhes ausentes.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Por que converter WebP para JPG?",
                "JPG ainda é exigido por alguns aplicativos, editores e formulários. A conversão ajuda quando o destino não aceita WebP.",
            ),
            (
                "O que acontece com a transparência do WebP?",
                "JPG não suporta canal alfa. As áreas transparentes precisam ser compostas sobre um fundo sólido na imagem resultante.",
            ),
            (
                "Um WebP animado continua animado em JPG?",
                "Não. JPG representa uma imagem estática e não preserva a animação do arquivo WebP.",
            ),
        ),
        related_tools=("jpg-to-webp", "webp-to-png", "png-to-jpg", "jpg-to-png", "images-to-pdf"),
        related_guides=("jpg-vs-png-vs-webp", "como-transformar-jpg-em-pdf"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "heic-to-jpg": ToolSeo(
        slug="heic-to-jpg",
        category="images",
        title="Converter HEIC para JPG Online Grátis | BoostConvert",
        description=(
            "Converta fotos HEIC para JPG online e escolha a qualidade JPEG disponível. "
            "A saída facilita a abertura em aplicativos sem suporte a HEIC."
        ),
        h1="Converter HEIC para JPG Online",
        intro=(
            "Transforme fotos HEIC, comuns em dispositivos Apple, em imagens JPG para ampliar "
            "a compatibilidade com visualizadores, editores e formulários. A conversão cria "
            "um novo arquivo e não altera a foto original no dispositivo."
        ),
        how_to=_steps(
            "Escolha uma foto com extensão HEIC.",
            "Baixe o JPG e confira orientação, cores e detalhes antes de compartilhar.",
        ),
        benefits=(
            "Gera um JPG aceito por uma ampla variedade de aplicativos.",
            "Oferece opções de qualidade JPEG no fluxo da ferramenta.",
            "Preserva o perfil ICC quando ele está disponível para o processamento.",
            "Não exige instalar um codec HEIC no dispositivo para realizar a conversão.",
        ),
        technical_notes=(
            "A ferramenta decodifica HEIC e salva a imagem visível como JPEG.",
            "JPEG usa compressão com perdas e não oferece canal alfa.",
            "Quando há transparência, a imagem é composta sobre fundo branco antes de salvar.",
        ),
        accepted_formats=("HEIC",),
        output_formats=("JPG",),
        limitations=(
            "Sequências, profundidade e outros recursos específicos do contêiner HEIC podem não ser representados em um único JPG.",
            "Metadados específicos, como dados de captura, podem não ser preservados na saída.",
            "Arquivos HEIC inválidos ou com codificação não suportada podem falhar.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Por que converter HEIC para JPG?",
                "JPG é aceito por mais aplicativos e formulários. A conversão é útil quando o programa de destino não consegue abrir HEIC.",
            ),
            (
                "A foto original é modificada?",
                "Não. Um novo JPG é gerado; o arquivo HEIC que permanece no seu dispositivo não é alterado.",
            ),
            (
                "Os metadados da foto serão mantidos?",
                "Não há garantia de preservação de todos os metadados. Se data, localização ou informações de captura forem importantes, verifique o JPG antes de descartar qualquer cópia.",
            ),
        ),
        related_tools=("heic-to-png", "jpg-to-png", "jpg-to-webp", "images-to-pdf", "png-to-jpg"),
        related_guides=("como-abrir-heic", "jpg-vs-png-vs-webp"),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "mp4-to-mp3": ToolSeo(
        slug="mp4-to-mp3",
        category="video",
        title="Converter MP4 para MP3 Online Grátis | BoostConvert",
        description=(
            "Extraia o áudio de um vídeo MP4 e converta para MP3 online. Escolha entre as "
            "taxas de bits disponíveis antes do processamento."
        ),
        h1="Converter MP4 para MP3 Online",
        intro=(
            "Crie um arquivo MP3 a partir da faixa de áudio de um vídeo MP4. O vídeo é "
            "descartado na saída e o áudio é codificado no bitrate escolhido para reprodução "
            "e compartilhamento em aplicativos compatíveis."
        ),
        how_to=_steps(
            "Selecione um vídeo MP4 que contenha uma faixa de áudio compatível.",
            "Baixe o MP3 e confira duração, volume e reprodução.",
        ),
        benefits=(
            "Extrai o áudio sem manter as imagens do vídeo no resultado.",
            "Oferece opções de bitrate de 128, 192, 256 e 320 kbps.",
            "Gera MP3 compatível com muitos players e dispositivos.",
            "Executa o processamento sem exigir editor de vídeo local.",
        ),
        technical_notes=(
            "O fluxo ignora o vídeo e codifica a faixa de áudio com o codec MP3 LAME.",
            "A qualidade de saída pode ser configurada entre os bitrates oferecidos pela interface.",
            "O MP3 contém apenas áudio; imagens, legendas e demais faixas não fazem parte do resultado.",
        ),
        accepted_formats=("MP4",),
        output_formats=("MP3",),
        limitations=(
            "O MP4 precisa conter uma faixa de áudio compatível.",
            "A conversão para MP3 é com perdas e não melhora a qualidade da fonte.",
            "Arquivos longos, grandes ou com codecs incomuns podem levar mais tempo ou falhar.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "O arquivo MP3 mantém o vídeo?",
                "Não. A saída contém apenas o áudio extraído; imagens, legendas e a faixa de vídeo são descartadas.",
            ),
            (
                "Qual bitrate devo escolher?",
                "Bitrates maiores preservam mais dados, mas geram arquivos maiores. Eles não recuperam qualidade que já não existe na faixa de áudio original.",
            ),
            (
                "Posso converter um MP4 sem áudio?",
                "Não há áudio para extrair nesse caso, portanto o processamento não consegue gerar um MP3 útil.",
            ),
        ),
        related_tools=("mp4-to-wav", "wav-to-mp3", "mp3-to-wav", "mp4-to-webm", "mp4-to-gif"),
        related_guides=("como-converter-mp4-para-mp3",),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
    "wav-to-mp3": ToolSeo(
        slug="wav-to-mp3",
        category="audio",
        title="Converter WAV para MP3 Online Grátis | BoostConvert",
        description=(
            "Converta áudio WAV para MP3 online e escolha entre as taxas de bits disponíveis "
            "para equilibrar tamanho e qualidade."
        ),
        h1="Converter WAV para MP3 Online",
        intro=(
            "Transforme um arquivo WAV em MP3 para obter uma saída amplamente compatível e, "
            "em muitos casos, menor. O áudio é recodificado com perdas no bitrate escolhido, "
            "portanto o resultado não é uma cópia sem perdas do WAV."
        ),
        how_to=_steps(
            "Escolha um arquivo de áudio WAV compatível.",
            "Baixe o MP3 e compare a reprodução e o tamanho com o arquivo original.",
        ),
        benefits=(
            "Gera MP3 compatível com muitos players, celulares e sistemas de áudio.",
            "Oferece opções de bitrate de 128, 192, 256 e 320 kbps.",
            "Pode reduzir de forma relevante o tamanho de arquivos WAV sem compressão.",
            "Não exige instalar um programa de edição de áudio.",
        ),
        technical_notes=(
            "O WAV é decodificado e recodificado com o codec MP3 LAME.",
            "A interface oferece bitrates constantes entre 128 e 320 kbps.",
            "A redução de tamanho depende da duração, dos canais, da taxa de amostragem e do WAV de origem.",
        ),
        accepted_formats=("WAV",),
        output_formats=("MP3",),
        limitations=(
            "MP3 usa compressão com perdas e descarta parte dos dados de áudio.",
            "Escolher bitrate acima da qualidade da fonte não recupera detalhes.",
            "WAVs danificados, muito grandes ou com codificações incomuns podem falhar.",
        ),
        security=_COMMON_SECURITY,
        faq=_faq(
            (
                "Converter WAV para MP3 perde qualidade?",
                "Sim, MP3 usa compressão com perdas. Um bitrate maior pode reduzir perdas perceptíveis, mas não torna o processo sem perdas.",
            ),
            (
                "O MP3 sempre fica menor que o WAV?",
                "Em WAVs sem compressão, normalmente fica menor, mas o tamanho exato depende da duração e das características dos dois arquivos.",
            ),
            (
                "Qual bitrate gera o menor arquivo?",
                "Entre as opções disponíveis, 128 kbps produz o menor arquivo. Bitrates maiores retêm mais dados e aumentam o tamanho.",
            ),
        ),
        related_tools=("mp3-to-wav", "wav-to-flac", "flac-to-mp3", "mp4-to-mp3", "ogg-to-mp3"),
        related_guides=("como-converter-mp4-para-mp3",),
        updated_at=UPDATED_AT,
        status="indexable",
    ),
}
TOOL_SEO: Mapping[str, ToolSeo] = MappingProxyType(_TOOL_SEO)
TOOLS_SEO = TOOL_SEO
PRIORITY_TOOL_SLUGS = tuple(_TOOL_SEO)


_FORMAT_LABELS = MappingProxyType(
    {
        "aac": "AAC",
        "avi": "AVI",
        "csv": "CSV",
        "doc": "DOC",
        "docx": "DOCX",
        "files": translatable("arquivos"),
        "flac": "FLAC",
        "gif": "GIF",
        "heic": "HEIC",
        "html": "HTML",
        "images": translatable("imagens"),
        "jpg": "JPG",
        "jpeg": "JPEG",
        "json": "JSON",
        "md": "Markdown",
        "mkv": "MKV",
        "mov": "MOV",
        "mp3": "MP3",
        "mp4": "MP4",
        "odp": "ODP",
        "ods": "ODS",
        "odt": "ODT",
        "ogg": "OGG",
        "pdf": "PDF",
        "png": "PNG",
        "ppt": "PPT",
        "pptx": "PPTX",
        "svg": "SVG",
        "txt": "TXT",
        "wav": "WAV",
        "webm": "WebM",
        "webp": "WebP",
        "wma": "WMA",
        "xls": "XLS",
        "xlsx": "XLSX",
        "zip": "ZIP",
    }
)

_IMAGE_FORMATS = frozenset({"heic", "images", "jpeg", "jpg", "png", "svg", "webp"})
_VIDEO_FORMATS = frozenset({"avi", "mkv", "mov", "mp4", "webm", "gif"})
_AUDIO_FORMATS = frozenset({"aac", "flac", "mp3", "ogg", "wav", "wma"})

_CATEGORY_RELATED = MappingProxyType(
    {
        "pdf": ("pdf-compress", "pdf-merge", "pdf-split", "pdf-to-docx", "pdf-to-jpg"),
        "documents": ("pdf-to-docx", "docx-to-pdf", "pdf-compress", "pdf-merge"),
        "images": ("jpg-to-png", "png-to-jpg", "jpg-to-webp", "heic-to-jpg"),
        "video": ("mp4-to-mp3", "mp4-to-wav", "mp4-to-webm", "mov-to-mp4"),
        "audio": ("wav-to-mp3", "mp4-to-mp3", "flac-to-mp3", "mp3-to-wav"),
    }
)

_CATEGORY_GUIDES = MappingProxyType(
    {
        "pdf": ("como-juntar-pdf", "como-dividir-pdf", "como-reduzir-pdf", "como-assinar-pdf", "como-converter-pdf-para-word"),
        "documents": ("como-converter-pdf-para-word", "como-transformar-jpg-em-pdf"),
        "images": ("jpg-vs-png-vs-webp", "como-abrir-heic", "como-transformar-jpg-em-pdf"),
        "video": ("como-enviar-video-grande-pelo-whatsapp", "como-converter-mp4-para-mp3"),
        "audio": ("como-converter-mp4-para-mp3",),
    }
)

_SPECIAL_ACTIONS = MappingProxyType(
    {
        "pdf-rotate": (
            "Girar PDF",
            "Gire páginas de um PDF que ficaram de lado ou de cabeça para baixo.",
            "Ideal para documentos escaneados ou fotografados na posição errada.",
        ),
        "pdf-protect": (
            "Proteger PDF com Senha",
            "Adicione uma senha a um PDF que você tem autorização para proteger.",
            "Só quem tiver a senha consegue abrir o documento enviado por e-mail.",
        ),
        "pdf-unlock": (
            "Desbloquear PDF e Remover Senha",
            "Remova a senha de um PDF quando você tem autorização e conhece a senha atual.",
            "O PDF sem senha abre direto, sem pedir a credencial a cada vez.",
        ),
        "pdf-extract-images": (
            "Extrair Imagens do PDF",
            "Extraia as imagens incorporadas em um PDF e baixe todas de uma vez.",
            "As imagens saem no tamanho em que foram guardadas dentro do documento.",
        ),
        "pdf-edit": (
            "Editar PDF",
            "Faça ajustes simples em um PDF e gere uma nova versão do documento.",
            "Útil para correções rápidas sem precisar de um editor de PDF instalado.",
        ),
        "pdf-organize": (
            "Reordenar Páginas do PDF",
            "Mude a ordem das páginas de um PDF e gere uma nova versão na sequência escolhida.",
            "Ajuda a montar o documento certo antes de enviar ou imprimir.",
        ),
        "pdf-watermark": (
            "Marca d'Água em PDF",
            "Adicione um texto como marca d'água em todas as páginas de um PDF.",
            "Bom para marcar cópias como rascunho, confidencial ou amostra.",
        ),
        "pdf-ocr": (
            "OCR de PDF Escaneado",
            "Reconheça o texto de um PDF escaneado e gere um PDF pesquisável, no plano PRO.",
            "Depois do OCR você pode buscar e copiar o texto do documento.",
        ),
        "pdf-ocr-docx": (
            "OCR de PDF Escaneado para Word",
            "Reconheça o texto de um PDF escaneado e gere um documento Word, no plano PRO.",
            "O texto reconhecido fica editável no Word, no Google Docs ou no LibreOffice.",
        ),
        "pdf-ocr-txt": (
            "OCR de PDF Escaneado para TXT",
            "Reconheça o texto de um PDF escaneado e gere um arquivo de texto, no plano PRO.",
            "Prático para copiar o conteúdo de páginas digitalizadas sem redigitar.",
        ),
        "image-compress": (
            "Comprimir Imagem",
            "Reduza o tamanho de imagens JPG, PNG e WEBP mantendo o formato original.",
            "Imagens menores carregam mais rápido em sites e passam nos limites de upload.",
        ),
        "image-resize": (
            "Redimensionar Imagem",
            "Mude a largura e a altura de imagens JPG, PNG e WEBP mantendo a proporção.",
            "Útil para fotos de perfil, anúncios e formulários com tamanho exigido.",
        ),
    }
)


_TOOLS_THAT_REWRITE_PDF = frozenset(
    {
        "pdf-compress-target",
        "pdf-extract-pages",
        "pdf-number-pages",
        "pdf-redact",
        "pdf-sign",
        "pdf-split-size",
        "pdf-to-pdfa",
        "pdf-compress",
        "pdf-edit",
        "pdf-merge",
        "pdf-ocr",
        "pdf-organize",
        "pdf-protect",
        "pdf-remove-pages",
        "pdf-rotate",
        "pdf-split",
        "pdf-unlock",
        "pdf-watermark",
    }
)
_DIGITAL_SIGNATURE_NOTICE = translatable(
    "Se o PDF tem assinatura digital, ela perde a validade no arquivo novo. Guarde o original e assine depois."
)


def normalize_slug(value: str) -> str:
    """Return a validated converter slug from a slug or public/processing path."""

    slug = str(value or "").strip().lower().split("?", 1)[0].split("#", 1)[0]

    for prefix in ("/tools/", "/convert/"):
        if slug.startswith(prefix):
            slug = slug[len(prefix) :]
            break

    slug = slug.strip("/")

    if not slug or re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) is None:
        raise ValueError(f"Invalid SEO tool slug: {value!r}")

    return slug


def _format_label(value: str) -> str:
    key = value.strip().lower()

    return translate(_FORMAT_LABELS.get(key, key.replace("-", " ").upper()))


def _infer_category(slug: str, source: str | None, target: str | None) -> str:
    formats = {item for item in (source, target) if item}

    if slug.startswith("image-"):
        return "images"

    if slug.startswith("pdf-") or "pdf" in formats:
        return "pdf"

    if formats & _IMAGE_FORMATS:
        return "images"

    if source in _VIDEO_FORMATS:
        return "video"

    if formats & _AUDIO_FORMATS:
        return "audio"

    if formats & _VIDEO_FORMATS:
        return "video"

    return "documents"


def _parse_accept(accept: str | None, source: str | None) -> tuple[str, ...]:
    if accept:
        formats = tuple(
            dict.fromkeys(
                _format_label(part.strip().lstrip("."))
                for part in str(accept).split(",")
                if part.strip().lstrip(".")
            )
        )

        if formats:
            return formats

    return (_format_label(source),) if source else (translate("Consulte a ferramenta"),)


def _fallback_related(slug: str, category: str) -> tuple[str, ...]:
    return tuple(item for item in _CATEGORY_RELATED[category] if item != slug)[:5]


def build_fallback_tool_seo(
    slug: str,
    *,
    name: str | None = None,
    accept: str | None = None,
) -> ToolSeo:
    """Build restrained SEO copy for a slug validated by the functional catalog.

    The function does not verify that a converter exists.  Callers must perform
    that check before exposing the returned record on an indexable page.
    """

    normalized = normalize_slug(slug)
    source: str | None = None
    target: str | None = None

    if "-to-" in normalized:
        source, target = normalized.split("-to-", 1)

    category = _infer_category(normalized, source, target)
    accepted_formats = _parse_accept(accept, source)

    if source and target:
        source_label = _format_label(source)
        target_label = _format_label(target)
        source_profile = get_format_profile(source)
        target_profile = get_format_profile(target)
        labels = {"source": source_label, "target": target_label}
        h1 = translate("Converter {source} para {target} Online", **labels)
        title = f"{h1} | BoostConvert"
        lead = translate(
            "Converta {source} para {target} online e grátis, direto no navegador.",
            **labels,
        )
        description = f"{lead} {target_profile.use}"
        opening = translate(
            "Transforme {source} em {target} pelo navegador, sem instalar programas.",
            **labels,
        )
        intro = f"{opening} {source_profile.what} {target_profile.what}"
        output_formats = (target_label,)
        how_to_question = translate("Como converter {source} para {target} online?", **labels)
        technical_notes = (
            translate(
                "A ferramenta recebe {formats} e gera uma saída {target}.",
                formats=", ".join(accepted_formats),
                target=target_label,
            ),
            target_profile.caution,
            translate("A conversão cria um novo arquivo e não altera a cópia que permanece no dispositivo."),
        )
        limitations = (
            source_profile.caution,
            translate("Arquivos protegidos, corrompidos ou com recursos não suportados podem falhar."),
            translate("A troca de formato não aumenta a qualidade ou a resolução real do conteúdo original."),
        )
        extra_faq = (
            (
                translate("Por que converter {source} para {target}?", **labels),
                f"{target_profile.use} {source_profile.use}",
            ),
            (
                translate("A conversão de {source} para {target} mantém tudo igual?", **labels),
                f"{translate('Não há garantia de identidade entre formatos.')} {target_profile.caution}",
            ),
        )
    else:
        action_name, action_description, action_use = localize(
            _SPECIAL_ACTIONS.get(
                normalized,
                (
                    str(name or normalized.replace("-", " ")).replace("->", " para ").strip().title(),
                    translatable("Use a ferramenta online e gere um novo arquivo a partir de uma entrada compatível."),
                    translatable("Tudo acontece no navegador, sem instalar programas."),
                ),
            )
        )
        h1 = translate("{action} Online", action=action_name)
        title = f"{h1} | BoostConvert"
        description = f"{action_description} {action_use}"
        separate_copy = translate(
            "O processamento cria um novo resultado e mantém separado o arquivo que permanece no seu dispositivo."
        )
        intro = f"{action_description} {separate_copy} {action_use}"
        output_formats = (translate("Consulte a ferramenta"),)
        how_to_question = translate("Como funciona a ferramenta {action}?", action=action_name)
        technical_notes = (
            translate("Formatos aceitos: {formats}.", formats=", ".join(accepted_formats)),
            translate("As opções exibidas pela própria ferramenta definem o processamento disponível."),
            translate("O resultado deve ser conferido antes de substituir ou descartar o arquivo original."),
        )
        limitations = (
            translate("Arquivos protegidos, corrompidos ou com recursos não suportados podem falhar."),
            translate("Os resultados dependem da estrutura e da integridade do arquivo enviado."),
            translate("A ferramenta não corrige automaticamente problemas existentes no conteúdo original."),
        )
        extra_faq = (
            (
                translate("O resultado será idêntico ao original?"),
                translate("O conteúdo é mantido, mas a ferramenta gera um arquivo novo. Confira o resultado antes de apagar o original."),
            ),
        )

    return ToolSeo(
        slug=normalized,
        category=category,
        title=title,
        description=description,
        h1=h1,
        intro=intro,
        how_to=localize(
            _steps(
                translate("Escolha um dos formatos aceitos: {formats}.", formats=", ".join(accepted_formats)),
                translate("Baixe o novo arquivo e confira o conteúdo no aplicativo de destino."),
            )
        ),
        benefits=(
            translate("Executa o processamento diretamente pelo fluxo online da plataforma."),
            translate("Gera um novo arquivo sem alterar a cópia mantida no dispositivo."),
            translate("Informa os formatos aceitos antes do envio."),
        ),
        technical_notes=technical_notes,
        accepted_formats=accepted_formats,
        output_formats=output_formats,
        limitations=limitations,
        security=localize(_COMMON_SECURITY),
        faq=_faq(
            (
                how_to_question,
                translate("Selecione um arquivo aceito, inicie o processamento e baixe o resultado quando a conversão terminar."),
            ),
            *extra_faq,
            (
                translate("O arquivo original é alterado?"),
                translate("Não. A plataforma cria um novo resultado; a cópia que está no seu dispositivo permanece separada."),
            ),
        ),
        related_tools=_fallback_related(normalized, category),
        related_guides=_CATEGORY_GUIDES[category],
        updated_at=UPDATED_AT,
        status="indexable",
    )


def warn_about_digital_signature(record: ToolSeo) -> ToolSeo:
    if record.slug not in _TOOLS_THAT_REWRITE_PDF:
        return record

    return replace(record, limitations=(translate(_DIGITAL_SIGNATURE_NOTICE), *record.limitations))


@cached_by_language(maxsize=512)
def get_tool_seo(
    slug: str,
    *,
    name: str | None = None,
    accept: str | None = None,
) -> ToolSeo:
    """Return explicit priority content or a restrained functional-tool fallback."""

    normalized = normalize_slug(slug)

    record = TOOL_SEO.get(normalized)

    if record is not None:
        return warn_about_digital_signature(localize(record))

    return warn_about_digital_signature(
        build_fallback_tool_seo(
            normalized,
            name=name,
            accept=accept,
        )
    )


def get_hub_seo(key: str) -> CategorySeo:
    """Return hub metadata by category key."""

    record = CATEGORIES[str(key).strip().lower()]

    return replace(localize(record), name=translate(record.name))


def get_page_seo(key: str) -> PageSeo:
    """Return institutional or collection-page metadata by key."""

    return localize(PAGES[str(key).strip().lower()])


@cached_by_language(maxsize=128)
def get_guide_seo(slug: str) -> GuideSeo | None:
    """Return an evergreen guide record by slug, or None when it does not exist."""

    return localize(GUIDES.get(slug))


def as_serializable_dict(record: Any) -> dict[str, Any]:
    """Convert a catalog dataclass to a JSON-friendly dictionary."""

    if not is_dataclass(record) or isinstance(record, type):
        raise TypeError("Expected a catalog dataclass instance.")

    def serialize(value: Any) -> Any:
        if isinstance(value, date):
            return value.isoformat()

        if isinstance(value, dict):
            return {key: serialize(item) for key, item in value.items()}

        if isinstance(value, (list, tuple)):
            return [serialize(item) for item in value]

        return value

    data = serialize(asdict(record))

    if isinstance(record, (ToolSeo, GuideSeo)):
        data["path"] = record.path
        data["url"] = public_url(record.path)
    elif hasattr(record, "path"):
        data["url"] = public_url(record.path)

    return data


to_dict = as_serializable_dict


__all__ = (
    "CATEGORIES",
    "GUIDES",
    "HUBS",
    "INSTITUTIONAL_PAGES",
    "PAGES",
    "PRIORITY_TOOL_SLUGS",
    "TOOL_SEO",
    "TOOLS_SEO",
    "CategorySeo",
    "FaqItem",
    "GuideSeo",
    "HowToStep",
    "PageSeo",
    "SeoStatus",
    "ToolSeo",
    "as_serializable_dict",
    "build_fallback_tool_seo",
    "get_guide_seo",
    "get_hub_seo",
    "get_page_seo",
    "get_tool_seo",
    "normalize_slug",
    "to_dict",
)
