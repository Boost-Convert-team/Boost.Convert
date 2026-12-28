from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

from i18n.messages import localize


@dataclass(frozen=True)
class FormatProfile:
    what: str
    use: str
    caution: str


_GENERIC_PROFILE = FormatProfile(
    what="O formato de destino é aberto pelos aplicativos que trabalham com esse tipo de arquivo.",
    use="Converter ajuda quando o programa ou o site de destino não aceita o formato atual.",
    caution="Recursos que não existem no formato de destino podem ser perdidos na conversão.",
)

FORMAT_PROFILES = MappingProxyType(
    {
        "aac": FormatProfile(
            what="AAC é um formato de áudio comprimido muito usado em celulares, no iTunes e em vídeos MP4.",
            use="AAC funciona bem em aparelhos Apple e em streaming, com bom som em arquivos pequenos.",
            caution="AAC é um formato com perdas, então regravar o áudio várias vezes reduz a qualidade aos poucos.",
        ),
        "avi": FormatProfile(
            what="AVI é um contêiner de vídeo antigo do Windows, comum em câmeras e arquivos baixados há anos.",
            use="AVI ainda é aceito por programas antigos de edição e por alguns aparelhos de DVD.",
            caution="Arquivos AVI podem usar codecs antigos que nem todo player moderno reconhece.",
        ),
        "csv": FormatProfile(
            what="CSV é uma tabela em texto simples, com valores separados por vírgula ou ponto e vírgula.",
            use="CSV é o formato mais aceito para importar dados em sistemas, bancos de dados e planilhas.",
            caution="CSV guarda só os valores: fórmulas, cores, mesclagens e várias abas não existem nele.",
        ),
        "doc": FormatProfile(
            what="DOC é o formato antigo do Microsoft Word, usado até a versão 2003.",
            use="DOC ainda abre em versões muito antigas do Word e em sistemas legados.",
            caution="Documentos DOC antigos podem ter fontes e objetos que versões novas exibem de outro jeito.",
        ),
        "docx": FormatProfile(
            what="DOCX é o formato atual do Microsoft Word, também aberto pelo Google Docs e pelo LibreOffice.",
            use="DOCX é o melhor formato quando o texto ainda precisa ser editado por outra pessoa.",
            caution="O layout de um DOCX depende das fontes instaladas em quem abre o arquivo.",
        ),
        "files": FormatProfile(
            what="Vários arquivos soltos podem ser enviados juntos para virar um único pacote.",
            use="Juntar arquivos facilita mandar tudo de uma vez por e-mail ou mensagem.",
            caution="Arquivos já comprimidos, como JPG e MP4, quase não diminuem dentro de um ZIP.",
        ),
        "flac": FormatProfile(
            what="FLAC é um formato de áudio sem perdas, que guarda o som exatamente como na gravação original.",
            use="FLAC é ideal para arquivar música com qualidade máxima e editar sem perder detalhes.",
            caution="Arquivos FLAC são grandes e nem todo celular, carro ou player toca esse formato.",
        ),
        "gif": FormatProfile(
            what="GIF é um formato de animação curta, sem som, com no máximo 256 cores por quadro.",
            use="GIF roda sozinho em quase qualquer site, chat e e-mail, sem precisar de player.",
            caution="GIF não tem áudio e fica pesado em animações longas ou com muitos detalhes.",
        ),
        "heic": FormatProfile(
            what="HEIC é o formato de foto padrão do iPhone, que ocupa menos espaço que o JPG com qualidade parecida.",
            use="HEIC economiza espaço no celular, mas muitos sites e programas do Windows não o abrem.",
            caution="Fotos HEIC podem guardar profundidade e sequências que o formato de destino não mantém.",
        ),
        "html": FormatProfile(
            what="HTML é o código de uma página da web, com texto, links, imagens e estilos.",
            use="HTML é o formato certo quando o conteúdo vai ser publicado ou lido em um navegador.",
            caution="Scripts, animações e estilos externos de uma página HTML não são reproduzidos no arquivo final.",
        ),
        "images": FormatProfile(
            what="Fotos e imagens JPG, PNG ou WebP podem ser reunidas em sequência, uma por página.",
            use="Reunir imagens em um só arquivo ajuda a enviar documentos fotografados pelo celular.",
            caution="A nitidez de cada página depende da resolução de cada imagem enviada.",
        ),
        "jpg": FormatProfile(
            what="JPG é o formato de foto mais comum, com compressão que deixa o arquivo pequeno.",
            use="JPG é aceito por praticamente todo site, rede social, celular e programa de imagem.",
            caution="JPG não tem transparência e perde um pouco de qualidade a cada nova compressão.",
        ),
        "jpeg": FormatProfile(
            what="JPEG é o mesmo formato do JPG, apenas com outra extensão no nome do arquivo.",
            use="JPEG é aceito por praticamente todo site, celular e programa de imagem.",
            caution="JPEG não tem transparência e perde um pouco de qualidade a cada nova compressão.",
        ),
        "json": FormatProfile(
            what="JSON é um formato de dados em texto usado por APIs, sistemas e aplicativos.",
            use="JSON é o formato mais prático para enviar dados estruturados entre sistemas.",
            caution="Dados JSON muito aninhados precisam ser achatados para caber em linhas e colunas.",
        ),
        "md": FormatProfile(
            what="Markdown é texto simples com marcações leves para títulos, listas, negrito e links.",
            use="Markdown é muito usado em documentação, README de projetos e anotações.",
            caution="Extensões de Markdown, como tabelas avançadas ou diagramas, podem não ser reconhecidas.",
        ),
        "mkv": FormatProfile(
            what="MKV é um contêiner de vídeo flexível, que aceita várias faixas de áudio e legendas no mesmo arquivo.",
            use="MKV é ótimo para guardar filmes com vários idiomas e legendas juntos.",
            caution="Muitos celulares, TVs e editores de vídeo não abrem MKV diretamente.",
        ),
        "mov": FormatProfile(
            what="MOV é o formato de vídeo da Apple, gerado pelo iPhone e pelo QuickTime.",
            use="MOV é bem aceito no Mac, no iPhone e em programas de edição profissional.",
            caution="Vídeos MOV do iPhone podem usar HEVC, que alguns programas do Windows não reproduzem.",
        ),
        "mp3": FormatProfile(
            what="MP3 é o formato de áudio mais compatível, aceito por celulares, carros, caixas de som e players.",
            use="MP3 é a escolha mais segura quando o áudio precisa tocar em qualquer aparelho.",
            caution="MP3 é um formato com perdas: converter de MP3 para outro formato não recupera a qualidade perdida.",
        ),
        "mp4": FormatProfile(
            what="MP4 é o formato de vídeo mais compatível, aceito por celulares, TVs, redes sociais e navegadores.",
            use="MP4 é a escolha mais segura para publicar, enviar por mensagem ou assistir em qualquer aparelho.",
            caution="A qualidade do MP4 depende do codec e da taxa de bits usados na conversão.",
        ),
        "odp": FormatProfile(
            what="ODP é o formato de apresentação do LibreOffice Impress, padrão aberto OpenDocument.",
            use="ODP é usado em escolas e órgãos públicos que adotam software livre.",
            caution="Transições e efeitos de uma apresentação ODP podem mudar em outros programas.",
        ),
        "ods": FormatProfile(
            what="ODS é o formato de planilha do LibreOffice Calc, padrão aberto OpenDocument.",
            use="ODS é usado em escolas e órgãos públicos que adotam software livre.",
            caution="Algumas fórmulas e formatações condicionais do ODS funcionam de outro jeito no Excel.",
        ),
        "odt": FormatProfile(
            what="ODT é o formato de texto do LibreOffice Writer, padrão aberto OpenDocument.",
            use="ODT é usado em escolas e órgãos públicos que adotam software livre.",
            caution="Estilos e campos de um ODT podem aparecer diferentes no Microsoft Word.",
        ),
        "ogg": FormatProfile(
            what="OGG é um formato de áudio aberto, comum em jogos, no Linux e em mensagens de voz.",
            use="OGG tem boa qualidade em arquivos pequenos e é livre de licenças.",
            caution="Muitos players de carro e aparelhos antigos não tocam arquivos OGG.",
        ),
        "pdf": FormatProfile(
            what="PDF é o formato de documento que mantém o mesmo layout em qualquer computador ou celular.",
            use="PDF é o formato mais aceito para enviar, imprimir e arquivar documentos oficiais.",
            caution="PDFs escaneados são imagens de páginas, então o texto só vira editável com OCR.",
        ),
        "png": FormatProfile(
            what="PNG é um formato de imagem sem perdas, com suporte a fundo transparente.",
            use="PNG é ideal para logos, prints de tela, ícones e imagens com texto.",
            caution="Fotos em PNG ficam bem maiores do que em JPG ou WebP.",
        ),
        "ppt": FormatProfile(
            what="PPT é o formato antigo do Microsoft PowerPoint, usado até a versão 2003.",
            use="PPT ainda abre em versões muito antigas do PowerPoint.",
            caution="Animações e mídias de um PPT antigo podem não ser reproduzidas como no original.",
        ),
        "pptx": FormatProfile(
            what="PPTX é o formato atual do Microsoft PowerPoint, também aberto pelo Google Slides.",
            use="PPTX é o melhor formato quando os slides ainda precisam ser editados.",
            caution="O visual dos slides depende das fontes disponíveis em quem abre o arquivo.",
        ),
        "svg": FormatProfile(
            what="SVG é uma imagem vetorial, feita de formas e linhas, que não perde nitidez ao ampliar.",
            use="SVG é ideal para logos, ícones e ilustrações usadas em sites e impressão.",
            caution="Fotos não viram vetores: o SVG gerado a partir de foto guarda a imagem original dentro dele.",
        ),
        "txt": FormatProfile(
            what="TXT é texto puro, sem formatação, que abre em qualquer editor e sistema.",
            use="TXT é o formato mais leve para guardar, copiar ou processar só o texto.",
            caution="TXT não guarda negrito, imagens, tabelas nem fontes.",
        ),
        "wav": FormatProfile(
            what="WAV é um formato de áudio sem compressão, com qualidade de estúdio.",
            use="WAV é o formato preferido para editar áudio, gravar e produzir música.",
            caution="Arquivos WAV são grandes: um minuto em qualidade de CD ocupa cerca de 10 MB.",
        ),
        "webm": FormatProfile(
            what="WebM é um formato de vídeo aberto criado para a web, leve e bem suportado nos navegadores.",
            use="WebM é ótimo para vídeos em sites, porque carrega rápido no Chrome, Firefox e Edge.",
            caution="Alguns aparelhos Apple e editores antigos não abrem WebM.",
        ),
        "webp": FormatProfile(
            what="WebP é um formato de imagem do Google que deixa fotos menores que JPG com qualidade parecida.",
            use="WebP acelera sites e economiza espaço, com suporte a transparência.",
            caution="Alguns programas antigos e sites de cadastro ainda não aceitam WebP.",
        ),
        "wma": FormatProfile(
            what="WMA é o formato de áudio da Microsoft, comum em músicas antigas do Windows Media Player.",
            use="WMA ainda aparece em coleções de música gravadas no Windows há muitos anos.",
            caution="Celulares, iPhones e carros costumam não tocar WMA.",
        ),
        "xls": FormatProfile(
            what="XLS é o formato antigo do Microsoft Excel, usado até a versão 2003.",
            use="XLS ainda é exportado por sistemas antigos de bancos, ERPs e órgãos públicos.",
            caution="XLS tem limite de 65.536 linhas e pode guardar macros antigas.",
        ),
        "xlsx": FormatProfile(
            what="XLSX é o formato atual do Microsoft Excel, também aberto pelo Google Planilhas.",
            use="XLSX é o melhor formato para planilhas com várias abas, fórmulas e formatação.",
            caution="Macros e conexões externas de uma planilha não são levadas para outros formatos.",
        ),
        "zip": FormatProfile(
            what="ZIP é um pacote compactado que reúne vários arquivos em um só.",
            use="ZIP abre nativamente no Windows, no Mac e na maioria dos celulares.",
            caution="Arquivos já comprimidos, como JPG e MP4, quase não diminuem dentro de um ZIP.",
        ),
    }
)


def get_format_profile(format_key: str | None) -> FormatProfile:
    return localize(FORMAT_PROFILES.get(str(format_key or "").lower(), _GENERIC_PROFILE))
