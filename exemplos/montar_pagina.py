"""Monta a página pública (GitHub Pages), que usa o motor hospedado em outro endereço.

    python exemplos/montar_pagina.py saida/ https://garimpo-yuyukiin.onrender.com/

A interface é a mesma do ``garimpo web``. A galeria de exemplo é varrida aqui, com o motor de verdade,
e o resultado vai junto num JSON: ela funciona até com o servidor dormindo.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gerar_demo import gerar

from garimpo.config import Config
from garimpo.interfaces.api import PASTA_WEB, VarreduraSaida
from garimpo.modelos import Alvo, Baixado
from garimpo.nucleo import servico

API_PADRAO = "https://garimpo-yuyukiin.onrender.com/"


@contextmanager
def servir(pasta: Path) -> Iterator[str]:
    servidor = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(pasta))
    )
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_address[1]}/"
    finally:
        servidor.shutdown()
        servidor.server_close()


async def varrer_galeria(url: str) -> dict[str, object]:
    """Varredura e, para cada endereço que não baixa, o motivo dado pelo motor."""
    config = Config(permitir_rede_local=True, usar_proxy_do_ambiente=False)
    resultado = await servico.varrer(url, config, sondar=True)
    falhas: dict[str, str] = {}

    def anotar(baixado: Baixado) -> None:
        if baixado.erro:
            falhas[baixado.alvo.url] = baixado.erro

    alvos = [Alvo(url=v.url, formato=v.formato) for i in resultado.itens for v in i.variantes]
    with tempfile.TemporaryDirectory() as pasta:
        await servico.baixar(
            alvos, Path(pasta) / "teste.zip", config, pagina=url, ao_progredir=anotar
        )
    return {**VarreduraSaida.de(resultado).model_dump(mode="json"), "falhas": falhas}


def montar(destino: Path, api: str) -> None:
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(PASTA_WEB, destino / "static", ignore=shutil.ignore_patterns("index.html"))
    pagina = (PASTA_WEB / "index.html").read_text(encoding="utf-8")
    (destino / "index.html").write_text(
        pagina.replace("<title>", f'<meta name="garimpo-api" content="{api}" />\n  <title>', 1),
        encoding="utf-8",
    )
    galeria = gerar(destino / "galeria")
    with servir(galeria) as url:
        dados = json.dumps(asyncio.run(varrer_galeria(url)), ensure_ascii=False)
    # endereços relativos: a galeria funciona em qualquer domínio e pasta
    (galeria / "varredura.json").write_text(dados.replace(url, "./"), encoding="utf-8")
    print(f"página montada em {destino}")


if __name__ == "__main__":
    pasta, api = [*sys.argv[1:], *("exemplos/pagina", API_PADRAO)[len(sys.argv) - 1 :]]
    montar(Path(pasta), api)
