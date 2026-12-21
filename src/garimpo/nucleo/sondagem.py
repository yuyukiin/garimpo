"""Requisições pequenas que completam a varredura antes do download.

:func:`conferir_arquivos` sempre roda e descobre o tamanho de vídeos, áudios e documentos.
:func:`sondar_dimensoes` é opcional: muitas imagens não declaram tamanho no HTML, o que deixa o filtro de tamanho mínimo
"cego". Com a sondagem ligada, o Garimpo pede só o começo de cada arquivo
(``Range: bytes=0-65535``) e lê largura/altura do cabeçalho com o Pillow.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable, Sequence

from garimpo.config import Config
from garimpo.erros import GarimpoErro
from garimpo.formatos import Categoria, categoria_de
from garimpo.modelos import ItemMidia, Origem, Variante
from garimpo.nucleo.hls import Permitido
from garimpo.nucleo.validacao import ler_dimensoes_parciais
from garimpo.rede.cliente import ClienteSeguro
from garimpo.rede.robots import VerificadorRobots

logger = logging.getLogger(__name__)

MAX_CONFERIDOS = 100
PRAZO_CONFERENCIA_S = 10.0


async def conferir_arquivos(
    itens: Sequence[ItemMidia], cliente: ClienteSeguro, config: Config, permitido: Permitido
) -> None:
    """Descobre o tamanho do que não é imagem e descarta link de "foto" que abre uma página.

    Pede um byte só de cada arquivo. É um extra: quem falha ou estoura o prazo fica sem tamanho.
    """
    pendentes = [
        (item, v)
        for item in itens
        for v in item.variantes
        if v.bytes is None and v.formato != "m3u8" and _precisa_conferir(v)
    ][:MAX_CONFERIDOS]
    if not pendentes:
        return
    semaforo = asyncio.Semaphore(config.concorrencia)

    async def conferir(item: ItemMidia, variante: Variante) -> None:
        async with semaforo:
            try:
                if not await permitido(variante.url):
                    return
                resposta = await cliente.ler(
                    variante.url, max_bytes=1, headers={"Range": "bytes=0-0"}, truncar=True
                )
            except GarimpoErro as exc:
                logger.debug("sem tamanho url=%s erro=%s", variante.url, exc)
                return
        if resposta.content_type == "text/html" and len(item.variantes) > 1:
            item.variantes.remove(variante)
            return
        variante.bytes = _tamanho_total(
            resposta.headers.get("content-range"),
            resposta.headers.get("content-length"),
            resposta.status,
        )

    try:
        async with asyncio.timeout(PRAZO_CONFERENCIA_S):
            await asyncio.gather(*(conferir(item, v) for item, v in pendentes))
    except TimeoutError:
        logger.info("prazo para descobrir tamanhos esgotado")


def _precisa_conferir(variante: Variante) -> bool:
    if categoria_de(variante.formato) is not Categoria.IMAGEM:
        return True
    return variante.origem is Origem.LINK and variante.largura is None


async def sondar_dimensoes(
    itens: Iterable[ItemMidia],
    cliente: ClienteSeguro,
    config: Config,
    robots: VerificadorRobots | None = None,
) -> int:
    """Preenche largura/altura/formato das variantes sem largura conhecida.

    Retorna quantas variantes foram medidas. Falhas são silenciosas (ficam desconhecidas).
    """
    itens = list(itens)
    pendentes = [v for item in itens for v in item.variantes if _imagem_sem_medida(v)]
    if not pendentes:
        return 0

    semaforo = asyncio.Semaphore(config.concorrencia)
    headers = {"Range": f"bytes=0-{config.bytes_sondagem - 1}", "Accept": "image/*,*/*;q=0.8"}

    async def medir(variante: Variante) -> bool:
        async with semaforo:
            try:
                if robots is not None and not await robots.permitido(variante.url):
                    return False
                resposta = await cliente.ler(
                    variante.url, max_bytes=config.bytes_sondagem, headers=headers, truncar=True
                )
            except GarimpoErro as exc:
                logger.debug("sondagem falhou url=%s erro=%s", variante.url, exc)
                return False
        if resposta.status not in (200, 206):
            return False
        variante.bytes = _tamanho_total(
            resposta.headers.get("content-range"),
            resposta.headers.get("content-length"),
            resposta.status,
        )
        info = await asyncio.to_thread(ler_dimensoes_parciais, resposta.conteudo)
        if info is None:
            return False
        variante.largura, variante.altura = info.largura, info.altura
        variante.formato = info.formato or variante.formato
        return True

    resultados = await asyncio.gather(*(medir(v) for v in pendentes))
    for item in itens:
        item.variantes.sort(key=Variante.chave_ordenacao)
    medidas = sum(resultados)
    logger.info("sondagem mediu %d de %d variantes sem tamanho", medidas, len(pendentes))
    return medidas


def _imagem_sem_medida(variante: Variante) -> bool:
    return variante.largura is None and categoria_de(variante.formato) is Categoria.IMAGEM


def _tamanho_total(
    content_range: str | None, content_length: str | None, status: int
) -> int | None:
    """Tamanho do arquivo inteiro: ``Content-Range: bytes 0-9/123456`` ou o ``Content-Length``."""
    if status == 206 and content_range and "/" in content_range:
        total = content_range.rsplit("/", 1)[1].strip()
        return int(total) if total.isdigit() else None
    if status == 200 and content_length and content_length.isdigit():
        return int(content_length)
    return None
