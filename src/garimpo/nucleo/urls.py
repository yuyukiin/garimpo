"""Funções puras sobre URLs de mídia: normalização, formato e chave canônica."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

from garimpo.formatos import EXTENSAO_PARA_FORMATO, MIME_PARA_FORMATO, Categoria, categoria_de

# Parâmetros de query que CDNs usam para redimensionar/converter a mesma imagem.
PARAMETROS_DE_TAMANHO = frozenset(
    {
        "w",
        "h",
        "width",
        "height",
        "size",
        "sz",
        "resize",
        "fit",
        "crop",
        "scale",
        "q",
        "quality",
        "dpr",
        "fm",
        "format",
        "f",
        "auto",
        "output",
        "im",
    }
)

# Sufixos de tamanho no nome do arquivo: -300x200 (WordPress), _640w, @2x, -scaled.
_SUFIXO_TAMANHO = re.compile(
    r"(?:[-_@.](?:\d{1,5}x\d{1,5}|\d{2,5}w|\d(?:\.\d+)?x|\d{3,4}p(?:\d\d)?|scaled|thumb(?:nail)?|small|medium|large))+$",
    re.IGNORECASE,
)

_ESQUEMAS_WEB = ("http", "https")


def normalizar_url_entrada(url: str) -> str:
    """Normaliza o link colado pelo usuário (adiciona ``https://`` se faltar)."""
    url = url.strip()
    if not url:
        return url
    if "://" not in url:
        url = f"https://{url.lstrip('/')}"
    return url


def resolver_url(bruta: str | None, base: str) -> str | None:
    """Resolve uma URL do HTML contra a base; descarta ``data:``, ``javascript:`` etc."""
    if not bruta:
        return None
    bruta = bruta.strip()
    if not bruta or bruta.startswith("#"):
        return None
    esquema = bruta.split(":", 1)[0].lower() if ":" in bruta.split("/", 1)[0] else ""
    if esquema and esquema not in _ESQUEMAS_WEB:
        return None
    absoluta = urljoin(base, bruta)
    partes = urlsplit(absoluta)
    if partes.scheme.lower() not in _ESQUEMAS_WEB or not partes.netloc:
        return None
    # Remove o fragmento e normaliza esquema/host para deduplicar.
    return urlunsplit(
        (partes.scheme.lower(), partes.netloc.lower(), partes.path or "/", partes.query, "")
    )


def formato_por_mime(mime: str | None) -> str | None:
    if not mime:
        return None
    return MIME_PARA_FORMATO.get(mime.split(";", 1)[0].strip().lower())


def formato_por_url(url: str) -> str | None:
    """Adivinha o formato pela extensão ou por parâmetros comuns de CDN (``fm=webp``)."""
    partes = urlsplit(url)
    extensao = PurePosixPath(unquote(partes.path)).suffix.lstrip(".").lower()
    if extensao in EXTENSAO_PARA_FORMATO:
        return EXTENSAO_PARA_FORMATO[extensao]
    for chave, valor in parse_qsl(partes.query):
        if chave.lower() in {"fm", "format", "f", "output"}:
            candidato = valor.lower()
            if candidato in EXTENSAO_PARA_FORMATO:
                return EXTENSAO_PARA_FORMATO[candidato]
    return None


def chave_canonica(url: str) -> str:
    """Chave que tende a ser igual para variantes da mesma imagem.

    ``foto-300x200.jpg``, ``foto.webp?w=1280`` e ``foto@2x.jpg`` viram a mesma chave.
    A heurística é conservadora: só remove sufixos e parâmetros típicos de tamanho.
    """
    partes = urlsplit(url)
    caminho = PurePosixPath(unquote(partes.path))
    radical = caminho.stem if caminho.suffix else caminho.name
    radical = _SUFIXO_TAMANHO.sub("", radical) or radical
    diretorio = str(caminho.parent)
    query = sorted(
        (chave, valor)
        for chave, valor in parse_qsl(partes.query, keep_blank_values=True)
        if chave.lower() not in PARAMETROS_DE_TAMANHO
    )
    sufixo_query = f"?{urlencode(query)}" if query else ""
    return f"{partes.netloc.lower()}{diretorio.rstrip('/')}/{radical.lower()}{sufixo_query}"


def chave_de_agrupamento(url: str, formato: str | None) -> str:
    """Chave que une avistagens da mesma mídia.

    Imagem e vídeo têm versões por tamanho, então usam a chave canônica. Nos outros casos só a URL
    exata une: ``edital.pdf`` e ``edital.docx`` são arquivos diferentes.
    """
    categoria = categoria_de(formato)
    if categoria in (Categoria.IMAGEM, Categoria.VIDEO):
        return f"{categoria.value}:{chave_canonica(url)}"
    return url


def nome_base(url: str) -> str:
    """Último segmento do caminho sem extensão (usado para nomear arquivos)."""
    caminho = PurePosixPath(unquote(urlsplit(url).path))
    return caminho.stem if caminho.suffix else caminho.name
