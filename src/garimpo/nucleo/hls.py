"""Vídeo em HLS (``.m3u8``): lê as qualidades e junta os segmentos num arquivo só.

Todas as requisições passam pelo :class:`ClienteSeguro`, então SSRF, retry e limite de bytes valem
para cada segmento. Vídeo cifrado (``EXT-X-KEY``) é recusado: o Garimpo não contorna proteção.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path
from typing import BinaryIO

from garimpo.config import Config
from garimpo.erros import ArquivoInvalido, GarimpoErro, RespostaInvalida, TamanhoExcedido
from garimpo.modelos import ItemMidia, Variante
from garimpo.nucleo.urls import resolver_url
from garimpo.rede.cliente import ClienteSeguro

logger = logging.getLogger(__name__)

MAX_BYTES_PLAYLIST = 2 * 1024 * 1024
_ATRIBUTO = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')

Permitido = Callable[[str], Awaitable[bool]]


@dataclass(slots=True, frozen=True)
class QualidadeHls:
    url: str
    largura: int | None
    altura: int | None
    banda: int
    audio_separado: bool


@dataclass(slots=True, frozen=True)
class Trecho:
    url: str
    inicio: int | None = None
    tamanho: int | None = None

    @property
    def headers(self) -> dict[str, str]:
        if self.tamanho is None or self.inicio is None:
            return {}
        return {"Range": f"bytes={self.inicio}-{self.inicio + self.tamanho - 1}"}


@dataclass(slots=True, frozen=True)
class Playlist:
    trechos: list[Trecho]
    fragmentado: bool
    """``True`` quando há segmento de inicialização (fMP4): o resultado é um ``.mp4``."""


def _linhas(texto: str) -> list[str]:
    linhas = [linha.strip() for linha in texto.lstrip("\ufeff").splitlines()]
    linhas = [linha for linha in linhas if linha]
    if not linhas or linhas[0] != "#EXTM3U":
        raise ArquivoInvalido("o endereço não devolveu uma playlist HLS")
    return linhas


def _atributos(linha: str) -> dict[str, str]:
    return {k: v.strip('"') for k, v in _ATRIBUTO.findall(linha.partition(":")[2])}


def ler_qualidades(texto: str, base: str) -> list[QualidadeHls]:
    """Qualidades de uma playlist mestre, da menor para a maior. Vazio se não for mestre."""
    linhas = _linhas(texto)
    grupos_de_audio = {
        a["GROUP-ID"]
        for a in (_atributos(x) for x in linhas if x.startswith("#EXT-X-MEDIA:"))
        if a.get("TYPE") == "AUDIO" and a.get("URI") and "GROUP-ID" in a
    }
    qualidades: dict[tuple[int | None, int | None], QualidadeHls] = {}
    for linha, seguinte in pairwise(linhas):
        if not linha.startswith("#EXT-X-STREAM-INF:"):
            continue
        url = resolver_url(seguinte, base)
        if seguinte.startswith("#") or url is None:
            continue
        atributos = _atributos(linha)
        largura, _, altura = atributos.get("RESOLUTION", "").partition("x")
        banda = atributos.get("BANDWIDTH", "")
        nova = QualidadeHls(
            url=url,
            largura=int(largura) if largura.isdigit() else None,
            altura=int(altura) if altura.isdigit() else None,
            banda=int(banda) if banda.isdigit() else 0,
            audio_separado=atributos.get("AUDIO") in grupos_de_audio,
        )
        # A mesma resolução pode vir em várias taxas; fica a melhor.
        chave = (nova.largura, nova.altura)
        if chave not in qualidades or nova.banda > qualidades[chave].banda:
            qualidades[chave] = nova
    return sorted(qualidades.values(), key=lambda q: (q.altura or 0, q.banda))


def ler_trechos(texto: str, base: str) -> Playlist:
    linhas = _linhas(texto)
    if "#EXT-X-ENDLIST" not in linhas:
        raise ArquivoInvalido("transmissão ao vivo não pode ser baixada")
    trechos: list[Trecho] = []
    mapa: Trecho | None = None
    faixa: tuple[int, int | None] | None = None
    fim_anterior: dict[str, int] = {}
    for linha in linhas:
        if linha.startswith("#EXT-X-KEY:") and _atributos(linha).get("METHOD") != "NONE":
            raise ArquivoInvalido("vídeo protegido por criptografia")
        if linha.startswith("#EXT-X-MAP:"):
            atributos = _atributos(linha)
            url = resolver_url(atributos.get("URI"), base)
            if url is None:
                raise ArquivoInvalido("playlist HLS sem o segmento inicial")
            novo = _com_faixa(url, _faixa(atributos.get("BYTERANGE")), {})
            if novo != mapa:
                mapa = novo
                trechos.append(novo)
        elif linha.startswith("#EXT-X-BYTERANGE:"):
            faixa = _faixa(linha.partition(":")[2])
        elif not linha.startswith("#"):
            url = resolver_url(linha, base)
            if url is None:
                raise ArquivoInvalido("playlist HLS com endereço inválido")
            trechos.append(_com_faixa(url, faixa, fim_anterior))
            faixa = None
    if not trechos:
        raise ArquivoInvalido("playlist HLS sem segmentos")
    return Playlist(trechos, fragmentado=mapa is not None)


def _faixa(valor: str | None) -> tuple[int, int | None] | None:
    tamanho, _, inicio = (valor or "").partition("@")
    if not tamanho.isdigit():
        return None
    return int(tamanho), int(inicio) if inicio.isdigit() else None


def _com_faixa(url: str, faixa: tuple[int, int | None] | None, fins: dict[str, int]) -> Trecho:
    """Sem ``@início``, a faixa continua de onde a anterior do mesmo arquivo parou."""
    if faixa is None:
        return Trecho(url)
    tamanho, inicio = faixa
    if inicio is None:
        inicio = fins.get(url, 0)
    fins[url] = inicio + tamanho
    return Trecho(url, inicio, tamanho)


async def expandir_qualidades(
    itens: Iterable[ItemMidia], cliente: ClienteSeguro, permitido: Permitido
) -> list[str]:
    """Troca cada playlist mestre pelas qualidades que ela oferece. Devolve avisos."""
    avisos: list[str] = []
    for item in itens:
        novas: list[Variante] = []
        for variante in item.variantes:
            if variante.formato != "m3u8":
                novas.append(variante)
                continue
            try:
                qualidades = await _buscar_qualidades(variante.url, cliente, permitido)
            except GarimpoErro as exc:
                logger.info("playlist ignorada url=%s erro=%s", variante.url, exc)
                novas.append(variante)
                continue
            completas = [q for q in qualidades if not q.audio_separado]
            if len(completas) < len(qualidades):
                avisos.append(
                    "um vídeo traz o áudio num arquivo separado; essas versões sairiam mudas"
                )
            novas += [
                replace(variante, url=q.url, largura=q.largura, altura=q.altura) for q in completas
            ] or [variante]
        item.variantes = sorted(novas, key=Variante.chave_ordenacao)
    return avisos


async def _buscar_qualidades(
    url: str, cliente: ClienteSeguro, permitido: Permitido
) -> list[QualidadeHls]:
    if not await permitido(url):
        return []
    resposta = await cliente.ler(url, max_bytes=MAX_BYTES_PLAYLIST)
    if resposta.status != 200:
        raise RespostaInvalida(f"HTTP {resposta.status}")
    return ler_qualidades(resposta.conteudo.decode("utf-8", "replace"), resposta.url)


async def baixar_hls(
    url: str,
    destino: Path,
    cliente: ClienteSeguro,
    config: Config,
    permitido: Permitido,
    headers: Mapping[str, str],
) -> str:
    """Grava os segmentos em ``destino`` e devolve o formato do arquivo (``mp4`` ou ``ts``)."""
    resposta = await cliente.ler(url, max_bytes=MAX_BYTES_PLAYLIST, headers=headers)
    if resposta.status != 200:
        raise RespostaInvalida(f"HTTP {resposta.status}")
    texto = resposta.conteudo.decode("utf-8", "replace")
    if qualidades := ler_qualidades(texto, resposta.url):
        melhor = qualidades[-1]
        if melhor.audio_separado:
            raise ArquivoInvalido("o áudio deste vídeo fica num arquivo separado")
        return await baixar_hls(melhor.url, destino, cliente, config, permitido, headers)

    playlist = ler_trechos(texto, resposta.url)
    with destino.open("wb") as arquivo:
        for trecho in playlist.trechos:
            if not await permitido(trecho.url):
                raise RespostaInvalida("robots.txt não permite um dos segmentos")
            await _gravar_trecho(trecho, arquivo, cliente, config, headers)
    return "mp4" if playlist.fragmentado else "ts"


async def _gravar_trecho(
    trecho: Trecho,
    arquivo: BinaryIO,
    cliente: ClienteSeguro,
    config: Config,
    headers: Mapping[str, str],
) -> None:
    restante = config.max_bytes_midia - arquivo.tell()
    if restante <= 0:
        raise TamanhoExcedido(f"vídeo passou de {config.max_bytes_midia} bytes")
    gravado = await cliente.gravar(
        trecho.url, arquivo, max_bytes=restante, headers={**headers, **trecho.headers}
    )
    esperado = 206 if trecho.headers else 200
    if gravado.status != esperado:
        raise RespostaInvalida(f"HTTP {gravado.status} num segmento do vídeo")
