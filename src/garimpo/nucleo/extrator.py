"""Extração das mídias de um HTML: imagens, vídeos, áudios, documentos e arquivos.

Fluxo:

1. Cada elemento relevante (``<img>`` + seu ``<picture>``, ``<video>``, link para PDF,
   ``<meta og:image>``, JSON-LD...) gera um **grupo** de avistamentos.
2. Grupos que compartilham uma URL idêntica ou a mesma :func:`chave_de_agrupamento` são unidos
   (union-find), assim ``og:image`` e o ``<img>`` do banner viram um item só.
3. Dentro de cada item, avistamentos da mesma URL são fundidos e as variantes ficam
   ordenadas da menor para a maior.

É uma função pura (bytes → itens): não faz rede, então é trivial de testar.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag, UnicodeDammit

from garimpo.formatos import Categoria, categoria_de
from garimpo.modelos import ItemMidia, Origem, Variante
from garimpo.nucleo.srcset import analisar_srcset
from garimpo.nucleo.urls import (
    chave_de_agrupamento,
    formato_por_mime,
    formato_por_url,
    resolver_url,
)

logger = logging.getLogger(__name__)

ATRIBUTOS_LAZY_SRC = ("data-src", "data-lazy-src", "data-original", "data-lazy", "data-url")
ATRIBUTOS_LAZY_SRCSET = ("data-srcset", "data-lazy-srcset")
RELS_ICONE = frozenset(
    {
        "icon",
        "shortcut",
        "apple-touch-icon",
        "apple-touch-icon-precomposed",
        "mask-icon",
        "fluid-icon",
    }
)
META_OG = frozenset({"og:image", "og:image:url", "og:image:secure_url"})
META_TWITTER = frozenset({"twitter:image", "twitter:image:src"})
META_MIDIA = {
    "og:video": Origem.VIDEO,
    "og:video:url": Origem.VIDEO,
    "og:video:secure_url": Origem.VIDEO,
    "twitter:player:stream": Origem.VIDEO,
    "og:audio": Origem.AUDIO,
    "og:audio:url": Origem.AUDIO,
    "og:audio:secure_url": Origem.AUDIO,
}
PLAYERS_EXTERNOS = {
    "youtube.com": "YouTube",
    "youtube-nocookie.com": "YouTube",
    "youtu.be": "YouTube",
    "vimeo.com": "Vimeo",
    "dailymotion.com": "Dailymotion",
    "twitch.tv": "Twitch",
    "spotify.com": "Spotify",
    "soundcloud.com": "SoundCloud",
}
# Vídeo e áudio sem extensão nem ``type``: o formato real é conferido depois do download.
FORMATO_PADRAO = {"video": "mp4", "audio": "mp3"}

_DECLARACAO_FUNDO = re.compile(r"background(?:-image)?\s*:([^;}]*)", re.IGNORECASE)
_URL_CSS = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE | re.DOTALL)
# Sites em React, Vue e afins mandam os dados da página num <script>, com as barras escapadas.
_BARRA_ESCAPADA = re.compile(r"\\+(?:/|u002[fF])")
_URL_SCRIPT = re.compile(r"""["'`(]((?:https?:)?/[^\s"'`<>(){}\\]{4,2000})""")
FORMATOS_IGNORADOS_EM_SCRIPT = frozenset({"json", "txt"})  # configuração do site, não conteúdo
MAX_URLS_DE_SCRIPT = 500
_TAMANHO_ICONE = re.compile(r"^(\d+)x(\d+)$", re.IGNORECASE)
_ALTURA_VIDEO = re.compile(r"(?<!\d)(\d{3,4})p(?:\d\d)?(?![a-z0-9])", re.IGNORECASE)


@dataclass(slots=True)
class _Grupo:
    """Avistamentos que, com certeza, são a mesma mídia (mesmo elemento HTML)."""

    variantes: list[Variante] = field(default_factory=list)
    alt: str | None = None
    previa: str | None = None


@dataclass(slots=True)
class Extracao:
    itens: list[ItemMidia]
    titulo: str | None
    avisos: list[str]


def extrair_midias(
    html: bytes | str,
    url_pagina: str,
    *,
    encoding: str | None = None,
    max_itens: int | None = None,
) -> Extracao:
    """Encontra todas as mídias do HTML e devolve itens agrupados e deduplicados."""
    sopa = BeautifulSoup(_decodificar(html, encoding), "lxml")
    base = _url_base(sopa, url_pagina)

    grupos = [g for g in _coletar_grupos(sopa, base) if g.variantes]
    itens = _consolidar(grupos)
    avisos = _avisos_de_player(sopa, base)
    if max_itens is not None and len(itens) > max_itens:
        avisos.append(f"a página tem {len(itens)} itens e o limite é {max_itens}")
        itens = _limitar(itens, max_itens)

    titulo = sopa.title.get_text(strip=True) if sopa.title else None
    logger.info(
        "extração concluída pagina=%s itens=%d variantes=%d",
        url_pagina,
        len(itens),
        sum(len(i.variantes) for i in itens),
    )
    return Extracao(itens=itens, titulo=titulo or None, avisos=avisos)


def _decodificar(html: bytes | str, encoding: str | None) -> str:
    """Bytes → texto. O charset do header HTTP vence; sem ele, detecta (``<meta charset>``, BOM...).

    Decodificar aqui, em vez de delegar ao parser, deixa o comportamento igual entre
    versões do lxml/bs4.
    """
    if isinstance(html, str):
        return html
    if encoding:
        try:
            return html.decode(encoding, errors="replace")
        except LookupError:
            logger.debug("charset desconhecido %r, detectando automaticamente", encoding)
    detectado = UnicodeDammit(html, is_html=True)
    return detectado.unicode_markup or html.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- coleta


def _url_base(sopa: BeautifulSoup, url_pagina: str) -> str:
    base_tag = sopa.find("base", href=True)
    if isinstance(base_tag, Tag):
        resolvida = resolver_url(_attr(base_tag, "href"), url_pagina)
        if resolvida:
            return resolvida
    return url_pagina


def _coletar_grupos(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    # Conteúdo primeiro (ordem da página), metadados e ícones no fim da grade.
    yield from _grupos_img(sopa, base)
    yield from _grupos_poster(sopa, base)
    yield from _grupos_audiovisual(sopa, base)
    yield from _grupos_ancora(sopa, base)
    yield from _grupos_embutidos(sopa, base)
    yield from _grupos_css(sopa, base)
    yield from _grupos_jsonld(sopa, base)
    yield from _grupos_script(sopa, base)
    yield from _grupos_meta(sopa, base)
    yield from _grupos_meta_midia(sopa, base)
    yield from _grupos_link(sopa, base)


def _grupos_img(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for img in sopa.find_all("img"):
        if not isinstance(img, Tag):
            continue
        grupo = _Grupo(alt=_texto(_attr(img, "alt")))
        largura_attr = _inteiro(_attr(img, "width"))
        altura_attr = _inteiro(_attr(img, "height"))

        src = resolver_url(_attr(img, "src"), base)
        if src:
            grupo.variantes.append(
                _variante(
                    src,
                    Origem.IMG,
                    largura_attr,
                    altura_attr,
                    descritor="atributos" if largura_attr else None,
                )
            )
        for atributo in ATRIBUTOS_LAZY_SRC:
            url = resolver_url(_attr(img, atributo), base)
            if url:
                grupo.variantes.append(_variante(url, Origem.LAZY, largura_attr, altura_attr))

        grupo.variantes.extend(_do_srcset(_attr(img, "srcset"), base, Origem.SRCSET, largura_attr))
        for atributo in ATRIBUTOS_LAZY_SRCSET:
            grupo.variantes.extend(
                _do_srcset(_attr(img, atributo), base, Origem.LAZY, largura_attr)
            )

        picture = img.find_parent("picture")
        if isinstance(picture, Tag):
            for source in picture.find_all("source"):
                if isinstance(source, Tag):
                    grupo.variantes.extend(_do_source(source, base, largura_attr))

        # Miniatura que abre a versão grande: <a href="foto.jpg"><img src="foto-mini.jpg"></a>
        ancora = img.find_parent("a", href=True)
        if isinstance(ancora, Tag) and grupo.variantes:
            grande = _alvo_de_link(ancora, base)
            if grande is not None and categoria_de(grande.formato) is Categoria.IMAGEM:
                grupo.variantes.append(grande)
        yield grupo


def _do_source(source: Tag, base: str, largura_img: int | None) -> Iterator[Variante]:
    formato_tipo = formato_por_mime(_attr(source, "type"))
    largura_source = _inteiro(_attr(source, "width")) or largura_img
    for atributo in ("srcset", *ATRIBUTOS_LAZY_SRCSET):
        for variante in _do_srcset(_attr(source, atributo), base, Origem.PICTURE, largura_source):
            variante.formato = formato_tipo or variante.formato
            yield variante


def _do_srcset(
    valor: str | None, base: str, origem: Origem, largura_base: int | None
) -> Iterator[Variante]:
    for candidato in analisar_srcset(valor):
        url = resolver_url(candidato.url, base)
        if not url:
            continue
        largura = candidato.largura
        if largura is None and candidato.densidade and largura_base:
            largura = round(largura_base * candidato.densidade)
        yield _variante(
            url,
            origem,
            largura,
            candidato.altura,
            densidade=candidato.densidade,
            descritor=candidato.descritor,
        )


def _grupos_meta(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    ultimo_og: _Grupo | None = None
    alt_og: str | None = None
    for meta in sopa.find_all("meta"):
        if not isinstance(meta, Tag):
            continue
        chave = (_attr(meta, "property") or _attr(meta, "name") or "").strip().lower()
        conteudo = _attr(meta, "content")
        if chave in META_OG or chave in META_TWITTER:
            url = resolver_url(conteudo, base)
            if not url:
                continue
            origem = Origem.OG if chave in META_OG else Origem.TWITTER
            grupo = _Grupo(variantes=[_variante(url, origem, None, None)])
            if origem is Origem.OG:
                ultimo_og = grupo
            yield grupo
        elif ultimo_og is not None and chave in {"og:image:width", "og:image:height"}:
            valor = _inteiro(conteudo)
            variante = ultimo_og.variantes[0]
            if chave.endswith("width"):
                variante.largura = valor
            else:
                variante.altura = valor
        elif ultimo_og is not None and chave == "og:image:type":
            ultimo_og.variantes[0].formato = (
                formato_por_mime(conteudo) or ultimo_og.variantes[0].formato
            )
        elif chave in {"og:image:alt", "twitter:image:alt"}:
            alt_og = _texto(conteudo)
            if ultimo_og is not None and ultimo_og.alt is None:
                ultimo_og.alt = alt_og


def _grupos_link(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for link in sopa.find_all("link"):
        if not isinstance(link, Tag):
            continue
        rels = {r.lower() for r in _lista(link.get("rel"))}
        href = resolver_url(_attr(link, "href"), base)

        if rels & RELS_ICONE:
            if not href:
                continue
            largura, altura = _tamanho_icone(_attr(link, "sizes"))
            variante = _variante(
                href, Origem.ICONE, largura, altura, descritor=_attr(link, "sizes")
            )
            variante.formato = formato_por_mime(_attr(link, "type")) or variante.formato
            yield _Grupo(variantes=[variante])
        elif "image_src" in rels and href:
            yield _Grupo(variantes=[_variante(href, Origem.OG, None, None)])
        elif "preload" in rels and (_attr(link, "as") or "").lower() == "image":
            grupo = _Grupo()
            if href:
                grupo.variantes.append(_variante(href, Origem.PRELOAD, None, None))
            grupo.variantes.extend(
                _do_srcset(_attr(link, "imagesrcset"), base, Origem.PRELOAD, None)
            )
            yield grupo


def _grupos_poster(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for video in sopa.find_all("video", poster=True):
        if isinstance(video, Tag):
            url = resolver_url(_attr(video, "poster"), base)
            if url:
                yield _Grupo(variantes=[_variante(url, Origem.POSTER, None, None)])


def _grupos_audiovisual(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for tag in sopa.find_all(["video", "audio"]):
        if not isinstance(tag, Tag):
            continue
        grupo = _Grupo(
            alt=_texto(_attr(tag, "aria-label") or _attr(tag, "title")),
            previa=resolver_url(_attr(tag, "poster"), base),
        )
        for fonte in (tag, *tag.find_all("source")):
            if isinstance(fonte, Tag):
                variante = _de_fonte(fonte, tag.name, base)
                if variante is not None:
                    grupo.variantes.append(variante)
        yield grupo


def _de_fonte(fonte: Tag, tipo: str, base: str) -> Variante | None:
    url = resolver_url(_attr(fonte, "src") or _attr(fonte, "data-src"), base)
    if url is None:
        return None
    origem = Origem.VIDEO if tipo == "video" else Origem.AUDIO
    rotulo = next(
        (r for a in ("size", "res", "label", "title") if (r := _attr(fonte, a)) is not None), None
    )
    altura = _altura_de_video(rotulo, url) if tipo == "video" else None
    variante = _variante(url, origem, None, altura, descritor=rotulo)
    variante.formato = (
        formato_por_mime(_attr(fonte, "type")) or variante.formato or FORMATO_PADRAO[tipo]
    )
    return variante


def _altura_de_video(rotulo: str | None, url: str) -> int | None:
    """``size="720"``, ``label="720p"`` ou ``filme-720p.mp4``. Players diferentes, mesma ideia."""
    if rotulo and rotulo.strip().isdigit() and 100 <= int(rotulo) <= 4320:
        return int(rotulo)
    for texto in (rotulo or "", urlsplit(url).path):
        if match := _ALTURA_VIDEO.search(texto):
            return int(match.group(1))
    return None


def _alvo_de_link(ancora: Tag, base: str) -> Variante | None:
    """Destino de um ``<a>``, só se a extensão for de um formato conhecido."""
    url = resolver_url(_attr(ancora, "href"), base)
    # "/wiki/Ficheiro:Foto.jpg" termina em .jpg, mas é a página que descreve o arquivo.
    if url is None or ":" in urlsplit(url).path:
        return None
    variante = _variante(url, Origem.LINK, None, None)
    if variante.formato is None:
        return None
    if categoria_de(variante.formato) is Categoria.VIDEO:
        variante.altura = _altura_de_video(None, url)
    return variante


def _grupos_ancora(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for ancora in sopa.find_all("a", href=True):
        if not isinstance(ancora, Tag):
            continue
        variante = _alvo_de_link(ancora, base)
        if variante is not None:
            rotulo = _texto(ancora.get_text(" ")) or _texto(
                _attr(ancora, "aria-label") or _attr(ancora, "title")
            )
            yield _Grupo(variantes=[variante], alt=rotulo)


def _grupos_embutidos(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for tag in sopa.find_all(["embed", "object", "iframe"]):
        if not isinstance(tag, Tag):
            continue
        url = resolver_url(_attr(tag, "data" if tag.name == "object" else "src"), base)
        if url is None:
            continue
        variante = _variante(url, Origem.EMBED, None, None)
        variante.formato = formato_por_mime(_attr(tag, "type")) or variante.formato
        if variante.formato is not None:
            yield _Grupo(variantes=[variante], alt=_texto(_attr(tag, "title")))


def _grupos_meta_midia(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for meta in sopa.find_all("meta"):
        if not isinstance(meta, Tag):
            continue
        origem = META_MIDIA.get((_attr(meta, "property") or _attr(meta, "name") or "").lower())
        url = resolver_url(_attr(meta, "content"), base) if origem else None
        # Sem extensão conhecida costuma ser o endereço de um player, não do arquivo.
        if origem is not None and url is not None and formato_por_url(url):
            altura = _altura_de_video(None, url) if origem is Origem.VIDEO else None
            yield _Grupo(variantes=[_variante(url, origem, None, altura)])


def _grupos_jsonld(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for script in sopa.find_all("script", type="application/ld+json"):
        try:
            dados = json.loads(script.get_text())
        except (ValueError, RecursionError):
            continue
        for objeto in _objetos(dados):
            conteudo = objeto.get("contentUrl")
            url = resolver_url(conteudo, base) if isinstance(conteudo, str) else None
            if url is None or formato_por_url(url) is None:
                continue
            nome, capa = objeto.get("name"), objeto.get("thumbnailUrl")
            if isinstance(capa, list):
                capa = capa[0] if capa else None
            yield _Grupo(
                variantes=[_variante(url, Origem.JSONLD, None, _altura_de_video(None, url))],
                alt=_texto(nome) if isinstance(nome, str) else None,
                previa=resolver_url(capa, base) if isinstance(capa, str) else None,
            )


def _grupos_script(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    """Mídia citada nos dados embutidos: é o que dá para ver de um site montado no navegador."""
    vistas: set[str] = set()
    for script in sopa.find_all("script", src=False):
        if script.get("type") == "application/ld+json":
            continue  # _grupos_jsonld lê com os nomes e as capas
        texto = _BARRA_ESCAPADA.sub("/", script.get_text()).replace("\\u0026", "&")
        for achado in _URL_SCRIPT.finditer(texto):
            url = resolver_url(achado.group(1), base)
            formato = formato_por_url(url) if url else None
            if url is None or formato is None or formato in FORMATOS_IGNORADOS_EM_SCRIPT:
                continue
            if url in vistas:
                continue
            vistas.add(url)
            yield _Grupo(
                variantes=[_variante(url, Origem.SCRIPT, None, _altura_de_video(None, url))]
            )
            if len(vistas) >= MAX_URLS_DE_SCRIPT:
                return


def _objetos(dados: Any) -> Iterator[dict[str, Any]]:
    pilha = [dados]
    while pilha:
        atual = pilha.pop()
        if isinstance(atual, dict):
            yield atual
            pilha.extend(atual.values())
        elif isinstance(atual, list):
            pilha.extend(atual)


def _avisos_de_player(sopa: BeautifulSoup, base: str) -> list[str]:
    nomes: set[str] = set()
    for quadro in sopa.find_all("iframe"):
        url = resolver_url(_attr(quadro, "src") or _attr(quadro, "data-src"), base)
        host = (urlsplit(url).hostname or "") if url else ""
        nomes |= {n for d, n in PLAYERS_EXTERNOS.items() if host == d or host.endswith(f".{d}")}
    if not nomes:
        return []
    return [f"há conteúdo de {', '.join(sorted(nomes))} na página, que não dá para baixar"]


def _grupos_css(sopa: BeautifulSoup, base: str) -> Iterator[_Grupo]:
    for elemento in sopa.find_all(style=True):
        if isinstance(elemento, Tag):
            rotulo = _texto(_attr(elemento, "aria-label") or _attr(elemento, "title"))
            for url in _urls_de_fundo(_attr(elemento, "style") or "", base):
                yield _Grupo(variantes=[_variante(url, Origem.CSS, None, None)], alt=rotulo)
    for estilo in sopa.find_all("style"):
        if isinstance(estilo, Tag):
            for url in _urls_de_fundo(estilo.get_text(), base):
                yield _Grupo(variantes=[_variante(url, Origem.CSS, None, None)])


def _urls_de_fundo(css: str, base: str) -> Iterator[str]:
    for declaracao in _DECLARACAO_FUNDO.finditer(css):
        for match in _URL_CSS.finditer(declaracao.group(1)):
            url = resolver_url(match.group(2), base)
            if url:
                yield url


# --------------------------------------------------------------------------- consolidação


class _UniaoBusca:
    def __init__(self, tamanho: int) -> None:
        self._pai = list(range(tamanho))

    def raiz(self, i: int) -> int:
        while self._pai[i] != i:
            self._pai[i] = self._pai[self._pai[i]]
            i = self._pai[i]
        return i

    def unir(self, a: int, b: int) -> None:
        ra, rb = self.raiz(a), self.raiz(b)
        if ra != rb:
            # mantém como raiz o grupo que apareceu primeiro, preservando a ordem da página
            self._pai[max(ra, rb)] = min(ra, rb)


def _consolidar(grupos: list[_Grupo]) -> list[ItemMidia]:
    uniao = _UniaoBusca(len(grupos))
    dono_da_chave: dict[str, int] = {}
    for indice, grupo in enumerate(grupos):
        for variante in grupo.variantes:
            for chave in (variante.url, chave_de_agrupamento(variante.url, variante.formato)):
                if chave in dono_da_chave:
                    uniao.unir(dono_da_chave[chave], indice)
                else:
                    dono_da_chave[chave] = indice

    por_raiz: dict[int, list[_Grupo]] = {}
    for indice, grupo in enumerate(grupos):
        por_raiz.setdefault(uniao.raiz(indice), []).append(grupo)

    return [_montar_item(membros) for _, membros in sorted(por_raiz.items())]


def _montar_item(membros: list[_Grupo]) -> ItemMidia:
    por_url: dict[str, Variante] = {}
    origens: list[str] = []
    for variante in (v for g in membros for v in g.variantes):
        if variante.origem.value not in origens:
            origens.append(variante.origem.value)
        if variante.url in por_url:
            por_url[variante.url].completar_com(variante)
        else:
            por_url[variante.url] = variante

    variantes = sorted(por_url.values(), key=Variante.chave_ordenacao)
    _completar_pela_proporcao(variantes)
    alt = next((g.alt for g in membros if g.alt), None)
    previa = next((g.previa for g in membros if g.previa), None)
    chave = chave_de_agrupamento(variantes[0].url, variantes[0].formato)
    identificador = hashlib.sha1(chave.encode(), usedforsecurity=False).hexdigest()[:12]
    return ItemMidia(id=identificador, variantes=variantes, alt=alt, origens=origens, previa=previa)


def _limitar(itens: list[ItemMidia], maximo: int) -> list[ItemMidia]:
    """Corta imagens antes do resto: numa página cheia de fotos, o PDF não pode sumir."""
    por_prioridade = sorted(itens, key=lambda item: item.categoria is Categoria.IMAGEM)
    mantidos = {item.id for item in por_prioridade[:maximo]}
    return [item for item in itens if item.id in mantidos]


def _completar_pela_proporcao(variantes: list[Variante]) -> None:
    """``srcset`` com ``w`` só informa a largura; se alguma variante do item tem as duas
    medidas, a altura das outras sai da mesma proporção (é a mesma imagem redimensionada)."""
    referencia = next((v for v in reversed(variantes) if v.largura and v.altura), None)
    if referencia is None or referencia.largura is None or referencia.altura is None:
        return
    proporcao = referencia.largura / referencia.altura
    for variante in variantes:
        if variante.largura and variante.altura is None:
            variante.altura = max(1, round(variante.largura / proporcao))


# --------------------------------------------------------------------------- utilitários


def _variante(
    url: str,
    origem: Origem,
    largura: int | None,
    altura: int | None,
    *,
    densidade: float | None = None,
    descritor: str | None = None,
) -> Variante:
    return Variante(
        url=url,
        origem=origem,
        largura=largura,
        altura=altura,
        densidade=densidade,
        descritor=descritor,
        formato=formato_por_url(url),
    )


def _attr(tag: Tag, nome: str) -> str | None:
    valor = tag.get(nome)
    if valor is None:
        return None
    if isinstance(valor, list):
        return " ".join(str(v) for v in valor)
    return str(valor)


def _lista(valor: object) -> Iterable[str]:
    if valor is None:
        return []
    if isinstance(valor, str):
        return valor.split()
    if isinstance(valor, Iterable):
        return [str(v) for v in valor]
    return []


def _inteiro(valor: str | None) -> int | None:
    if not valor:
        return None
    match = re.match(r"\s*(\d+)", valor)
    if not match:
        return None
    numero = int(match.group(1))
    return numero or None


def _texto(valor: str | None) -> str | None:
    if valor is None:
        return None
    limpo = " ".join(valor.split())
    return limpo[:300] or None


def _tamanho_icone(sizes: str | None) -> tuple[int | None, int | None]:
    """Pega o maior tamanho declarado em ``sizes="16x16 32x32"``."""
    melhores: tuple[int | None, int | None] = (None, None)
    for token in (sizes or "").split():
        if m := _TAMANHO_ICONE.match(token):
            largura, altura = int(m.group(1)), int(m.group(2))
            if melhores[0] is None or largura > melhores[0]:
                melhores = (largura, altura)
    return melhores
