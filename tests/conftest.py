"""Infra de testes: um "mini-internet" falso em memória, sem nenhuma conexão real.

* :class:`WebFalsa` registra respostas por URL e vira um ``httpx.MockTransport``;
* o resolvedor DNS falso diz que todo host é público (93.184.216.34), exceto os
  listados em ``hosts_privados``;
* :func:`gerar_imagem` cria imagens reais com Pillow para validar o pipeline de ponta a ponta.
"""

from __future__ import annotations

import io
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from PIL import Image

from garimpo.config import Config

FIXTURES = Path(__file__).parent / "fixtures"
IP_PUBLICO = "93.184.216.34"

Resposta = httpx.Response | Callable[[httpx.Request], httpx.Response]


def gerar_imagem(
    formato: str = "PNG", largura: int = 64, altura: int = 48, cor: str = "#d61cf5"
) -> bytes:
    buffer = io.BytesIO()
    modo = "RGB" if formato.upper() == "JPEG" else "RGBA"
    Image.new(modo, (largura, altura), cor).save(buffer, format=formato)
    return buffer.getvalue()


SVG_VALIDO = (
    b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="120" height="40">'
    b'<rect width="120" height="40" fill="#d61cf5"/></svg>'
)


@dataclass
class WebFalsa:
    rotas: dict[str, Resposta] = field(default_factory=dict)
    hosts_privados: dict[str, str] = field(default_factory=dict)
    chamadas: Counter[str] = field(default_factory=Counter)
    requisicoes: list[httpx.Request] = field(default_factory=list)

    def html(self, url: str, corpo: str | bytes, status: int = 200, charset: str = "utf-8") -> None:
        conteudo = corpo.encode(charset) if isinstance(corpo, str) else corpo
        self.rotas[url] = httpx.Response(
            status, content=conteudo, headers={"content-type": f"text/html; charset={charset}"}
        )

    def imagem(
        self, url: str, dados: bytes, content_type: str = "image/png", status: int = 200
    ) -> None:
        self.rotas[url] = httpx.Response(
            status, content=dados, headers={"content-type": content_type}
        )

    def responder(self, url: str, resposta: Resposta) -> None:
        self.rotas[url] = resposta

    def _handler(self, requisicao: httpx.Request) -> httpx.Response:
        url = str(requisicao.url)
        self.chamadas[url] += 1
        self.requisicoes.append(requisicao)
        resposta = self.rotas.get(url)
        if resposta is None:
            return httpx.Response(
                404, text="não encontrado", headers={"content-type": "text/plain"}
            )
        if callable(resposta):
            return resposta(requisicao)
        # Response é consumível uma vez só; devolve uma cópia a cada chamada
        return httpx.Response(
            resposta.status_code, headers=resposta.headers, content=resposta.content
        )

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handler)

    async def resolver(self, host: str) -> list[str]:
        return [self.hosts_privados.get(host, IP_PUBLICO)]

    def config(self, **mudancas: object) -> Config:
        base = Config(
            transport=self.transport,
            resolver=self.resolver,
            backoff_base=0.0,
            usar_proxy_do_ambiente=False,
        )
        return base.com(**mudancas)


@pytest.fixture
def web() -> WebFalsa:
    return WebFalsa()


@pytest.fixture
def html_completo() -> str:
    return (FIXTURES / "pagina_completa.html").read_text(encoding="utf-8")
