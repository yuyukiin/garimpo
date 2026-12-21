"""Respeito ao robots.txt seguindo a RFC 9309.

Regras de disponibilidade da RFC (seção 2.3.1):

* 2xx → interpreta as regras;
* 4xx → "indisponível": pode acessar tudo;
* 5xx ou erro de rede → "inalcançável": assume que **nada** pode ser acessado.

Os arquivos são cacheados por origem (esquema + host + porta) durante a execução e
cada origem é buscada uma única vez, mesmo com dezenas de downloads concorrentes.
"""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from garimpo.config import TOKEN_ROBOTS
from garimpo.erros import GarimpoErro
from garimpo.rede.cliente import ClienteSeguro

logger = logging.getLogger(__name__)

MAX_BYTES_ROBOTS = 512 * 1024  # a RFC exige processar pelo menos 500 KiB


class VerificadorRobots:
    def __init__(self, cliente: ClienteSeguro, token: str = TOKEN_ROBOTS) -> None:
        self._cliente = cliente
        self._token = token
        self._cache: dict[str, RobotFileParser] = {}
        self._travas: dict[str, asyncio.Lock] = {}

    async def permitido(self, url: str) -> bool:
        origem = _origem(url)
        regras = await self._regras(origem)
        return regras.can_fetch(self._token, url)

    async def _regras(self, origem: str) -> RobotFileParser:
        if origem in self._cache:
            return self._cache[origem]
        trava = self._travas.setdefault(origem, asyncio.Lock())
        async with trava:
            if origem not in self._cache:
                self._cache[origem] = await self._buscar(origem)
        return self._cache[origem]

    async def _buscar(self, origem: str) -> RobotFileParser:
        url_robots = f"{origem}/robots.txt"
        regras = RobotFileParser(url_robots)
        try:
            resposta = await self._cliente.ler(url_robots, max_bytes=MAX_BYTES_ROBOTS, truncar=True)
        except GarimpoErro as exc:
            logger.warning("robots.txt inalcançável em %s (%s): bloqueando a origem", origem, exc)
            regras.disallow_all = True  # type: ignore[attr-defined]
            return regras

        if 200 <= resposta.status < 300:
            texto = resposta.conteudo.decode(resposta.charset or "utf-8", errors="replace")
            regras.parse(texto.splitlines())
            logger.debug("robots.txt carregado de %s", origem)
        elif 400 <= resposta.status < 500:
            regras.allow_all = True  # type: ignore[attr-defined]
            logger.debug(
                "robots.txt ausente em %s (HTTP %s): acesso liberado", origem, resposta.status
            )
        else:
            regras.disallow_all = True  # type: ignore[attr-defined]
            logger.warning(
                "robots.txt respondeu HTTP %s em %s: bloqueando a origem", resposta.status, origem
            )
        return regras


def _origem(url: str) -> str:
    partes = urlsplit(url)
    return urlunsplit((partes.scheme.lower(), partes.netloc.lower(), "", "", ""))
