"""O que protege o servidor aberto: DNS rebinding, portas, CORS e franquia diária."""

from __future__ import annotations

from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import httpx
import pytest
from fastapi.testclient import TestClient

from garimpo.config import Config
from garimpo.erros import LimiteExcedido, UrlBloqueada
from garimpo.interfaces.api import criar_app
from garimpo.interfaces.limite import CotaDiaria
from garimpo.rede import conexao, seguranca
from garimpo.rede.cliente import ClienteSeguro
from tests.conftest import WebFalsa, gerar_imagem

SITE = "https://galeria.exemplo/"


async def test_conexao_usa_so_o_ip_validado(monkeypatch: pytest.MonkeyPatch) -> None:
    """O DNS responde uma vez. Quem conecta usa essa resposta, e não uma nova."""
    recebidos: list[str] = []

    class Servidor(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            recebidos.append(self.headers["Host"])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args: object) -> None:
            return None

    servidor = HTTPServer(("127.0.0.1", 0), Servidor)
    Thread(target=servidor.serve_forever, daemon=True).start()
    consultas: list[str] = []

    async def dns(host: str) -> list[str]:
        consultas.append(host)
        return ["127.0.0.1"]

    # finge que o servidor local é público; "site.invalid" não existe em DNS nenhum
    monkeypatch.setattr(seguranca, "ip_eh_publico", lambda ip: True)
    config = Config(resolver=dns, usar_proxy_do_ambiente=False, tentativas=1)
    try:
        async with ClienteSeguro(config) as cliente:
            url = f"http://site.invalid:{servidor.server_port}/"
            resposta = await cliente.ler(url, max_bytes=100)
    finally:
        servidor.shutdown()
    assert resposta.conteudo == b"ok"
    assert recebidos == [f"site.invalid:{servidor.server_port}"]
    assert consultas == ["site.invalid"]


async def test_conexao_recusa_ip_privado() -> None:
    async def dns(_: str) -> list[str]:
        return ["10.0.0.5"]

    rede = conexao.RedeVigiada(seguranca.GuardaRede(resolver=dns))
    with pytest.raises(UrlBloqueada):
        await rede.connect_tcp("interno.exemplo", 80)


@pytest.mark.parametrize(("porta", "status"), [(":22", 400), (":8080", 400), (":443", 200)])
def test_so_portas_web(web: WebFalsa, porta: str, status: int) -> None:
    web.html(SITE, '<img src="/a.png">')
    api = TestClient(criar_app(web.config(publico=True)))
    url = f"https://galeria.exemplo{porta}/"
    assert api.post("/api/varrer", json={"url": url}).status_code == status


def test_cors_so_para_a_pagina_oficial(web: WebFalsa) -> None:
    api = TestClient(criar_app(web.config(origens_permitidas="https://pagina.exemplo/")))
    cabecalho = "access-control-allow-origin"
    certa = api.get("/api/saude", headers={"Origin": "https://pagina.exemplo"})
    outra = api.get("/api/saude", headers={"Origin": "https://outra.exemplo"})
    assert certa.headers[cabecalho] == "https://pagina.exemplo"
    assert cabecalho not in outra.headers


def test_cota_diaria_vira_no_dia_seguinte() -> None:
    dia = [date(2026, 1, 1)]
    cota = CotaDiaria(100, hoje=lambda: dia[0])
    cota.gastar(100)
    with pytest.raises(LimiteExcedido):
        cota.conferir()
    dia[0] = date(2026, 1, 2)
    cota.conferir()


def test_cota_diaria_barra_downloads(web: WebFalsa) -> None:
    web.imagem(f"{SITE}a.png", gerar_imagem())
    web.responder(f"{SITE}robots.txt", httpx.Response(404))
    api = TestClient(criar_app(web.config(publico=True, max_bytes_por_dia=10)))
    pedido = {"pagina": SITE, "arquivos": [{"url": f"{SITE}a.png"}]}
    assert api.post("/api/baixar", json=pedido).status_code == 200
    assert api.post("/api/baixar", json=pedido).status_code == 429
