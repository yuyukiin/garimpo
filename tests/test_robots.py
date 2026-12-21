from __future__ import annotations

import asyncio

import httpx

from garimpo.rede.cliente import ClienteSeguro
from garimpo.rede.robots import VerificadorRobots
from tests.conftest import WebFalsa

ROBOTS = """
User-agent: *
Disallow: /privado/

User-agent: Garimpo
Disallow: /fotos/originais/
Allow: /fotos/
"""


async def test_regras_especificas_do_garimpo(web: WebFalsa) -> None:
    web.responder("https://site.exemplo/robots.txt", httpx.Response(200, text=ROBOTS))
    async with ClienteSeguro(web.config()) as cliente:
        robots = VerificadorRobots(cliente)
        assert await robots.permitido("https://site.exemplo/fotos/a.jpg")
        assert not await robots.permitido("https://site.exemplo/fotos/originais/a.jpg")
        # o grupo "Garimpo" substitui o "*": /privado/ não está nas regras dele
        assert await robots.permitido("https://site.exemplo/privado/a.jpg")


async def test_robots_404_libera_tudo(web: WebFalsa) -> None:
    async with ClienteSeguro(web.config()) as cliente:
        assert await VerificadorRobots(cliente).permitido("https://sem-robots.exemplo/qualquer.jpg")


async def test_robots_5xx_bloqueia_tudo(web: WebFalsa) -> None:
    web.responder("https://quebrado.exemplo/robots.txt", httpx.Response(503))
    async with ClienteSeguro(web.config(tentativas=1)) as cliente:
        assert not await VerificadorRobots(cliente).permitido("https://quebrado.exemplo/a.jpg")


async def test_robots_buscado_uma_vez_por_origem_mesmo_em_paralelo(web: WebFalsa) -> None:
    web.responder("https://site.exemplo/robots.txt", httpx.Response(200, text=ROBOTS))
    async with ClienteSeguro(web.config()) as cliente:
        robots = VerificadorRobots(cliente)
        await asyncio.gather(
            *(robots.permitido(f"https://site.exemplo/fotos/{i}.jpg") for i in range(20))
        )
    assert web.chamadas["https://site.exemplo/robots.txt"] == 1
