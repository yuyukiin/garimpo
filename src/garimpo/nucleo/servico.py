"""Casos de uso do Garimpo. É a única porta de entrada que as interfaces usam.

* :func:`varrer` — busca a página e lista as mídias (o ``scan``);
* :func:`baixar` — baixa alvos já escolhidos e empacota (usado pela API);
* :func:`garimpar` — varre, escolhe a qualidade e baixa num passo só (usado pela CLI).
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from garimpo.config import Config
from garimpo.erros import BloqueadoPorRobots, LimiteExcedido, RespostaInvalida, TamanhoExcedido
from garimpo.formatos import Categoria, categoria_de
from garimpo.modelos import (
    Alvo,
    Baixado,
    ItemMidia,
    Origem,
    ResultadoVarredura,
    Resumo,
    Status,
    Variante,
)
from garimpo.nucleo.downloader import Downloader
from garimpo.nucleo.empacotador import Empacotador, Modo
from garimpo.nucleo.extrator import extrair_midias
from garimpo.nucleo.hls import expandir_qualidades
from garimpo.nucleo.qualidade import Filtro, Qualidade, escolher_variante, selecionar_alvos
from garimpo.nucleo.sondagem import conferir_arquivos, sondar_dimensoes
from garimpo.nucleo.urls import (
    formato_por_mime,
    formato_por_url,
    nome_base,
    normalizar_url_entrada,
)
from garimpo.nucleo.validacao import ler_dimensoes_parciais
from garimpo.rede.cliente import ClienteSeguro
from garimpo.rede.robots import VerificadorRobots

logger = logging.getLogger(__name__)

CONTENT_TYPES_HTML = frozenset({"text/html", "application/xhtml+xml", ""})

AoProgredir = Callable[[Baixado], None]
"""Chamado assim que cada download termina (antes da deduplicação)."""


@dataclass(slots=True)
class ResultadoGarimpo:
    varredura: ResultadoVarredura
    alvos: list[Alvo]
    resumo: Resumo


async def varrer(url: str, config: Config, *, sondar: bool = False) -> ResultadoVarredura:
    """Busca a página e devolve os itens encontrados."""
    url = normalizar_url_entrada(url)
    async with ClienteSeguro(config) as cliente:
        robots = VerificadorRobots(cliente) if config.respeitar_robots else None
        return await _varrer(url, cliente, config, robots, sondar=sondar)


async def baixar(
    alvos: Sequence[Alvo],
    destino: Path,
    config: Config,
    *,
    pagina: str,
    filtro: Filtro | None = None,
    modo: Modo = "zip",
    parametros: dict[str, Any] | None = None,
    ao_progredir: AoProgredir | None = None,
) -> Resumo:
    """Baixa alvos já escolhidos e grava o pacote em ``destino``."""
    async with ClienteSeguro(config) as cliente:
        robots = VerificadorRobots(cliente) if config.respeitar_robots else None
        return await _baixar(
            alvos,
            destino,
            cliente,
            config,
            robots,
            pagina=pagina,
            filtro=filtro,
            modo=modo,
            parametros=parametros,
            ao_progredir=ao_progredir,
        )


async def garimpar(
    url: str,
    destino: Path,
    config: Config,
    *,
    qualidade: Qualidade = Qualidade.MAX,
    filtro: Filtro | None = None,
    modo: Modo = "zip",
    sondar: bool = False,
    ao_varrer: Callable[[ResultadoVarredura, list[Alvo]], None] | None = None,
    ao_progredir: AoProgredir | None = None,
) -> ResultadoGarimpo:
    """Fluxo completo: varre, escolhe uma variante por item e baixa."""
    url = normalizar_url_entrada(url)
    filtro = filtro or Filtro()
    async with ClienteSeguro(config) as cliente:
        robots = VerificadorRobots(cliente) if config.respeitar_robots else None
        varredura = await _varrer(url, cliente, config, robots, sondar=sondar)
        alvos = selecionar_alvos(varredura.itens, qualidade, filtro)
        pre_filtrados = _pre_filtrados(varredura.itens, qualidade, filtro)
        if ao_varrer is not None:
            ao_varrer(varredura, alvos)
        parametros = {
            "qualidade": qualidade.value,
            "min_largura": filtro.min_largura,
            "min_altura": filtro.min_altura,
            "tipos": sorted(filtro.tipos) if filtro.tipos else None,
            "categorias": sorted(filtro.categorias) if filtro.categorias else None,
            "sondar": sondar,
            "respeitar_robots": config.respeitar_robots,
        }
        resumo = await _baixar(
            alvos,
            destino,
            cliente,
            config,
            robots,
            pagina=varredura.pagina,
            filtro=filtro,
            modo=modo,
            parametros=parametros,
            ao_progredir=ao_progredir,
            pre_filtrados=pre_filtrados,
        )
    return ResultadoGarimpo(varredura=varredura, alvos=alvos, resumo=resumo)


# --------------------------------------------------------------------------- internos


async def _varrer(
    url: str,
    cliente: ClienteSeguro,
    config: Config,
    robots: VerificadorRobots | None,
    *,
    sondar: bool,
) -> ResultadoVarredura:
    logger.info("varrendo %s", url)
    await cliente.guarda.validar(url)  # SSRF antes do robots, para o erro ser o correto
    if robots is not None and not await robots.permitido(url):
        raise BloqueadoPorRobots(f"o robots.txt de {url} não permite o acesso do Garimpo")

    try:
        resposta = await cliente.ler(url, max_bytes=config.max_bytes_pagina)
    except TamanhoExcedido:
        formato = formato_por_url(url)
        if formato is None:
            raise
        return await _resultado_direto(url, formato, None, cliente, config, robots)
    if resposta.status == 429:
        raise LimiteExcedido("O site limitou as consultas. Tente novamente mais tarde.")
    if resposta.status >= 400:
        raise RespostaInvalida(f"a página respondeu HTTP {resposta.status}")
    if resposta.content_type not in CONTENT_TYPES_HTML:
        formato = formato_por_mime(resposta.content_type) or formato_por_url(resposta.url)
        if formato is None:
            raise RespostaInvalida(
                f"o link não é uma página nem um arquivo conhecido ({resposta.content_type})"
            )
        return await _resultado_direto(
            resposta.url, formato, resposta.conteudo, cliente, config, robots
        )

    extracao = await asyncio.to_thread(
        extrair_midias,
        resposta.conteudo,
        resposta.url,
        encoding=resposta.charset,
        max_itens=config.max_itens,
    )
    avisos = list(extracao.avisos)
    avisos += await _completar(extracao.itens, cliente, config, robots)
    if sondar:
        medidas = await sondar_dimensoes(extracao.itens, cliente, config, robots)
        avisos.append(f"sondagem mediu {medidas} variante(s)")
    if not extracao.itens:
        avisos.append(
            "nada encontrado no HTML; se o site monta a página com JavaScript, o Garimpo não enxerga"
        )
    return ResultadoVarredura(
        pagina=resposta.url,
        titulo=extracao.titulo,
        itens=extracao.itens,
        varrido_em=datetime.now(UTC),
        avisos=avisos,
    )


async def _completar(
    itens: Sequence[ItemMidia],
    cliente: ClienteSeguro,
    config: Config,
    robots: VerificadorRobots | None,
) -> list[str]:
    """Busca o que o HTML não diz: qualidades do HLS e tamanho dos arquivos."""

    async def permitido(url: str) -> bool:
        return robots is None or await robots.permitido(url)

    avisos = await expandir_qualidades(itens, cliente, permitido)
    await conferir_arquivos(itens, cliente, config, permitido)
    return avisos


async def _resultado_direto(
    url: str,
    formato: str,
    conteudo: bytes | None,
    cliente: ClienteSeguro,
    config: Config,
    robots: VerificadorRobots | None,
) -> ResultadoVarredura:
    """O link colado já é o arquivo (um PDF, um vídeo...), não uma página."""
    variante = Variante(url=url, origem=Origem.LINK, formato=formato)
    if conteudo is not None:
        variante.bytes = len(conteudo)
        if categoria_de(formato) is Categoria.IMAGEM:
            info = await asyncio.to_thread(ler_dimensoes_parciais, conteudo)
            if info is not None:
                variante.largura, variante.altura = info.largura, info.altura
    nome = nome_base(url) or None
    item = ItemMidia(id="direto", variantes=[variante], alt=nome, origens=[Origem.LINK.value])
    avisos = await _completar([item], cliente, config, robots)
    return ResultadoVarredura(
        pagina=url, titulo=nome, itens=[item], varrido_em=datetime.now(UTC), avisos=avisos
    )


async def _baixar(
    alvos: Sequence[Alvo],
    destino: Path,
    cliente: ClienteSeguro,
    config: Config,
    robots: VerificadorRobots | None,
    *,
    pagina: str,
    filtro: Filtro | None,
    modo: Modo,
    parametros: dict[str, Any] | None,
    ao_progredir: AoProgredir | None,
    pre_filtrados: Sequence[tuple[Alvo, str]] = (),
) -> Resumo:
    alvos = _sem_urls_repetidas(alvos)[: config.max_itens]
    logger.info("baixando %d arquivos de %s para %s", len(alvos), pagina, destino)
    with (
        tempfile.TemporaryDirectory(prefix="garimpo-") as pasta_temporaria,
        Empacotador(
            destino,
            pagina=pagina,
            total_alvos=len(alvos) + len(pre_filtrados),
            modo=modo,
            max_bytes_total=config.max_bytes_total,
            parametros=parametros,
        ) as pacote,
    ):
        downloader = Downloader(
            cliente, config, robots, pasta_temporaria=Path(pasta_temporaria), referer=pagina
        )
        # itens descartados antes do download também entram no manifest (auditoria)
        agora = datetime.now(UTC)
        for deslocamento, (alvo, motivo) in enumerate(pre_filtrados, start=len(alvos) + 1):
            pacote.adicionar(
                Baixado(
                    indice=deslocamento,
                    alvo=alvo,
                    status=Status.FILTRADA,
                    concluido_em=agora,
                    erro=motivo,
                )
            )
        # Os downloads terminam fora de ordem, mas são gravados na ordem da página
        # (buffer de reordenação): assim a deduplicação é determinística — a primeira
        # ocorrência na página é a que fica, a outra vira "duplicada".
        pendentes: dict[int, Baixado] = {}
        proximo = 1
        async for baixado in downloader.baixar(alvos, filtro):
            if ao_progredir is not None:
                ao_progredir(baixado)
            pendentes[baixado.indice] = baixado
            while proximo in pendentes:
                # escrita fora do event loop; um único consumidor, então o zip é seguro
                await asyncio.to_thread(pacote.adicionar, pendentes.pop(proximo))
                proximo += 1
    return pacote.resumo


def _pre_filtrados(
    itens: Sequence[ItemMidia], qualidade: Qualidade, filtro: Filtro
) -> list[tuple[Alvo, str]]:
    """Itens que o filtro eliminou só com os metadados do HTML (sem baixar)."""
    if not filtro.ativo:
        return []
    descartados: list[tuple[Alvo, str]] = []
    for item in itens:
        if escolher_variante(item, qualidade, filtro) is None:
            maior = item.maior
            motivo = "pré-filtro: " + filtro.motivo_reprovacao(
                maior.largura, maior.altura, maior.formato
            )
            alvo = Alvo(
                url=maior.url,
                item_id=item.id,
                origem=maior.origem.value,
                alt=item.alt,
                formato=maior.formato,
            )
            descartados.append((alvo, motivo))
    return descartados


def _sem_urls_repetidas(alvos: Sequence[Alvo]) -> list[Alvo]:
    vistos: set[str] = set()
    unicos: list[Alvo] = []
    for alvo in alvos:
        if alvo.url not in vistos:
            vistos.add(alvo.url)
            unicos.append(alvo)
    return unicos
