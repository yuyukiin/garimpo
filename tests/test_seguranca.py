from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from garimpo.erros import (
    ErroDeRede,
    RedirecionamentosDemais,
    TamanhoExcedido,
    UrlBloqueada,
    UrlInvalida,
)
from garimpo.rede.cliente import ClienteSeguro
from garimpo.rede.seguranca import GuardaRede, ip_eh_publico
from tests.conftest import WebFalsa


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.3.4",
        "192.168.0.10",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "2002:7f00:1::",
        "224.0.0.1",
        "lixo",
    ],
)
def test_ips_nao_publicos(ip: str) -> None:
    assert not ip_eh_publico(ip)


@pytest.mark.parametrize("ip", ["93.184.216.34", "8.8.8.8", "2606:4700:4700::1111"])
def test_ips_publicos(ip: str) -> None:
    assert ip_eh_publico(ip)


async def _resolver_falso(host: str) -> list[str]:
    return {"interno.exemplo": ["10.1.2.3"], "misto.exemplo": ["93.184.216.34", "127.0.0.1"]}.get(
        host, ["93.184.216.34"]
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "http://app.localhost/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://interno.exemplo/x.png",
        "http://misto.exemplo/x.png",  # basta UM IP privado para bloquear
    ],
)
async def test_guarda_bloqueia_destinos_internos(url: str) -> None:
    with pytest.raises(UrlBloqueada):
        await GuardaRede(resolver=_resolver_falso).validar(url)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://x.exemplo/a",
        "gopher://x",
        "http:///semhost",
        "http://x.exemplo:99999/",
    ],
)
async def test_guarda_recusa_urls_invalidas(url: str) -> None:
    with pytest.raises(UrlInvalida):
        await GuardaRede(resolver=_resolver_falso).validar(url)


async def test_guarda_libera_publico_e_rede_local_quando_permitido() -> None:
    await GuardaRede(resolver=_resolver_falso).validar("https://site.exemplo/a.png")
    await GuardaRede(permitir_rede_local=True, resolver=_resolver_falso).validar(
        "http://127.0.0.1:8765/"
    )


def test_ip_conectado_privado_e_bloqueado() -> None:
    guarda = GuardaRede()
    guarda.verificar_ip_conectado("93.184.216.34", "https://x")
    guarda.verificar_ip_conectado(None, "https://x")
    with pytest.raises(UrlBloqueada):
        guarda.verificar_ip_conectado("10.0.0.1", "https://x")


async def test_redirecionamento_para_ip_privado_e_bloqueado(web: WebFalsa) -> None:
    web.responder(
        "https://publico.exemplo/foto.jpg",
        httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"}),
    )
    async with ClienteSeguro(web.config()) as cliente:
        with pytest.raises(UrlBloqueada):
            await cliente.ler("https://publico.exemplo/foto.jpg", max_bytes=1000)
    assert web.chamadas["http://169.254.169.254/latest/meta-data/"] == 0


async def test_redirecionamento_publico_e_seguido(web: WebFalsa) -> None:
    web.responder("https://a.exemplo/x", httpx.Response(301, headers={"location": "/y"}))
    web.responder("https://a.exemplo/y", httpx.Response(200, content=b"ok"))
    async with ClienteSeguro(web.config()) as cliente:
        resposta = await cliente.ler("https://a.exemplo/x", max_bytes=1000)
    assert resposta.conteudo == b"ok"
    assert resposta.url == "https://a.exemplo/y"


async def test_loop_de_redirecionamento(web: WebFalsa) -> None:
    web.responder("https://a.exemplo/loop", httpx.Response(302, headers={"location": "/loop"}))
    async with ClienteSeguro(web.config(max_redirecionamentos=3)) as cliente:
        with pytest.raises(RedirecionamentosDemais):
            await cliente.ler("https://a.exemplo/loop", max_bytes=1000)
    assert web.chamadas["https://a.exemplo/loop"] == 4


async def test_limite_por_content_length(web: WebFalsa) -> None:
    web.responder("https://a.exemplo/grande", httpx.Response(200, content=b"x" * 5000))
    async with ClienteSeguro(web.config()) as cliente:
        with pytest.raises(TamanhoExcedido, match="content-length"):
            await cliente.ler("https://a.exemplo/grande", max_bytes=1000)


async def test_limite_por_streaming_sem_content_length(web: WebFalsa) -> None:
    async def pedacos() -> AsyncIterator[bytes]:
        for _ in range(5):
            yield b"x" * 600

    def gerador(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=pedacos())  # stream sem content-length

    web.responder("https://a.exemplo/stream", gerador)
    async with ClienteSeguro(web.config()) as cliente:
        with pytest.raises(TamanhoExcedido, match="passou de"):
            await cliente.ler("https://a.exemplo/stream", max_bytes=1000)
        truncada = await cliente.ler("https://a.exemplo/stream", max_bytes=1000, truncar=True)
    assert len(truncada.conteudo) == 1000


async def test_retry_em_503_e_depois_sucesso(web: WebFalsa) -> None:
    respostas = iter([httpx.Response(503), httpx.Response(503), httpx.Response(200, content=b"ok")])
    web.responder("https://a.exemplo/instavel", lambda _: next(respostas))
    async with ClienteSeguro(web.config(tentativas=3)) as cliente:
        resposta = await cliente.ler("https://a.exemplo/instavel", max_bytes=100)
    assert resposta.status == 200
    assert web.chamadas["https://a.exemplo/instavel"] == 3


async def test_retry_em_erro_de_transporte_esgota(web: WebFalsa) -> None:
    def falha(requisicao: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("demorou", request=requisicao)

    web.responder("https://a.exemplo/lento", falha)
    async with ClienteSeguro(web.config(tentativas=2)) as cliente:
        with pytest.raises(ErroDeRede, match="ConnectTimeout"):
            await cliente.ler("https://a.exemplo/lento", max_bytes=100)
    assert web.chamadas["https://a.exemplo/lento"] == 2


async def test_user_agent_identificado(web: WebFalsa) -> None:
    web.responder("https://a.exemplo/", httpx.Response(200))
    async with ClienteSeguro(web.config()) as cliente:
        await cliente.ler("https://a.exemplo/", max_bytes=10)
    assert web.requisicoes[0].headers["user-agent"].startswith("Garimpo/")
