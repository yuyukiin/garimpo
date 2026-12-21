"""Ponta a ponta com sockets de verdade: a página demo servida em 127.0.0.1.

Não usa internet: sobe um ``http.server`` numa thread, numa porta livre, e roda o
pipeline completo pela CLI, passando pelo transporte real do httpx (inclusive a
checagem de IP pós-conexão e o robots.txt da demo).
"""

from __future__ import annotations

import csv
import importlib.util
import io
import threading
import zipfile
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from garimpo.interfaces import cli

RAIZ = Path(__file__).resolve().parents[1]


class _SemLog(SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        return None


@pytest.fixture(scope="module")
def servidor_demo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    spec = importlib.util.spec_from_file_location("gerar_demo", RAIZ / "exemplos" / "gerar_demo.py")
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    pasta = modulo.gerar(tmp_path_factory.mktemp("demo") / "site")

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), partial(_SemLog, directory=str(pasta)))
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{servidor.server_address[1]}/"
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    for variavel in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.delenv(variavel, raising=False)
    return CliRunner()


def test_sem_flag_a_protecao_ssrf_bloqueia_localhost(servidor_demo: str, runner: CliRunner) -> None:
    resultado = runner.invoke(cli.app, ["-s", "scan", servidor_demo])
    assert resultado.exit_code == 1
    assert "UrlBloqueada" in resultado.output


def test_baixar_demo_completa(servidor_demo: str, runner: CliRunner, tmp_path: Path) -> None:
    resultado = runner.invoke(
        cli.app,
        [
            "-s",
            "baixar",
            servidor_demo,
            "--min-largura",
            "200",
            "--saida",
            str(tmp_path),
            "--permitir-rede-local",
        ],
    )
    assert resultado.exit_code == 0, resultado.output

    (pacote,) = tmp_path.glob("*.zip")
    arquivo = zipfile.ZipFile(pacote)
    linhas = list(csv.DictReader(io.StringIO(arquivo.read("manifest.csv").decode("utf-8"))))
    status = {linha["url"].rsplit("/", 1)[-1]: linha["status"] for linha in linhas}

    assert status["hero-1920w.webp"] == "ok"  # maior variante do <picture>
    assert status["lazy-1200.webp"] == "ok"  # lazy-load
    assert status["banner-fundo.jpg"] == "ok"  # background-image inline
    assert status["repetida-copia.png"] == "duplicada"  # mesmo hash
    assert status["quebrada.jpg"] == "erro"  # HTML disfarçado de .jpg
    assert status["rascunho.jpg"] == "bloqueada_robots"
    assert status["pixel.gif"] == "filtrada"  # 1x1 < 200px
    assert status["geodo-720p.mp4"] == "ok"  # maior qualidade do <video>
    assert {status[n] for n in ("sinos.wav", "catalogo.pdf", "roteiro.docx", "tudo.zip")} == {"ok"}
    assert sum(s == "ok" for s in status.values()) == 17
    assert "002_hero-1920w.webp" in arquivo.namelist()
