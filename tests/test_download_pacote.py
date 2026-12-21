"""Downloader + validação + empacotador, ponta a ponta sobre a web falsa."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import zipfile
from pathlib import Path

import httpx
import pytest

from garimpo.erros import ArquivoInvalido, RespostaInvalida
from garimpo.modelos import Alvo, Status
from garimpo.nucleo import servico
from garimpo.nucleo.nomes import nome_arquivo, sanitizar
from garimpo.nucleo.qualidade import Filtro
from garimpo.nucleo.validacao import validar_content_type, validar_imagem
from tests.conftest import SVG_VALIDO, WebFalsa, gerar_imagem

PAGINA = "https://galeria.exemplo/"


def _ler_zip(caminho: Path) -> tuple[zipfile.ZipFile, dict, list[dict[str, str]]]:
    arquivo = zipfile.ZipFile(caminho)
    manifest = json.loads(arquivo.read("manifest.json"))
    linhas = list(csv.DictReader(io.StringIO(arquivo.read("manifest.csv").decode("utf-8"))))
    return arquivo, manifest, linhas


@pytest.fixture
def web_galeria(web: WebFalsa) -> WebFalsa:
    jpg = gerar_imagem("JPEG", 800, 600, "#ffd23f")
    web.imagem(f"{PAGINA}a.jpg", jpg, "image/jpeg")
    web.imagem(f"{PAGINA}a-copia.jpg", jpg, "image/jpeg")  # mesmo conteúdo, outra URL
    web.imagem(f"{PAGINA}b.png", gerar_imagem("PNG", 300, 200), "image/png")
    web.imagem(f"{PAGINA}icone.png", gerar_imagem("PNG", 16, 16), "image/png")
    web.imagem(f"{PAGINA}logo.svg", SVG_VALIDO, "image/svg+xml")
    web.imagem(f"{PAGINA}cdn.webp", gerar_imagem("WEBP", 640, 480), "application/octet-stream")
    web.imagem(f"{PAGINA}falsa.jpg", b"<html>erro 500 bonitinho</html>", "image/jpeg")
    web.imagem(f"{PAGINA}html.jpg", b"<html></html>", "text/html")
    web.imagem(f"{PAGINA}corrompida.png", gerar_imagem("PNG", 100, 100)[:60], "image/png")
    return web


async def test_pipeline_completo_gera_zip_e_manifests(
    web_galeria: WebFalsa, tmp_path: Path
) -> None:
    nomes = [
        "a.jpg",
        "a-copia.jpg",
        "b.png",
        "icone.png",
        "logo.svg",
        "cdn.webp",
        "falsa.jpg",
        "html.jpg",
        "corrompida.png",
        "nao-existe.jpg",
    ]
    alvos = [
        Alvo(url=f"{PAGINA}{n}", item_id=f"id{i}", origem="img", alt=f"alt {i}")
        for i, n in enumerate(nomes)
    ]
    destino = tmp_path / "saida.zip"

    resumo = await servico.baixar(
        alvos,
        destino,
        web_galeria.config(respeitar_robots=False),
        pagina=PAGINA,
        filtro=Filtro.criar(min_largura=32),
        parametros={"qualidade": "max"},
    )

    assert (resumo.ok, resumo.duplicadas, resumo.filtradas, resumo.erros) == (4, 1, 1, 4)
    arquivo, manifest, linhas = _ler_zip(destino)

    assert sorted(arquivo.namelist()) == [
        "001_a.jpg",
        "003_b.png",
        "005_logo.svg",
        "006_cdn.webp",
        "manifest.csv",
        "manifest.json",
    ]
    assert manifest["pagina"] == PAGINA
    assert manifest["parametros"] == {"qualidade": "max"}
    assert manifest["resumo"]["ok"] == 4
    assert [linha["indice"] for linha in linhas] == [str(i) for i in range(1, 11)]

    por_url = {linha["url"].rsplit("/", 1)[-1]: linha for linha in linhas}
    assert por_url["a.jpg"]["status"] == "ok"
    assert (
        por_url["a.jpg"]["largura"],
        por_url["a.jpg"]["altura"],
        por_url["a.jpg"]["formato"],
    ) == ("800", "600", "jpg")
    assert len(por_url["a.jpg"]["sha256"]) == 64
    assert por_url["a-copia.jpg"]["status"] == "duplicada"
    assert por_url["a-copia.jpg"]["duplicada_de"] == "001_a.jpg"
    assert por_url["icone.png"]["status"] == "filtrada"
    assert "largura 16px" in por_url["icone.png"]["erro"]
    assert por_url["logo.svg"]["formato"] == "svg" and por_url["logo.svg"]["largura"] == "120"
    assert por_url["cdn.webp"]["formato"] == "webp"  # octet-stream aceito, conteúdo validado
    assert (
        por_url["falsa.jpg"]["status"] == "erro"
        and "ArquivoInvalido" in por_url["falsa.jpg"]["erro"]
    )
    assert "content-type não é imagem" in por_url["html.jpg"]["erro"]
    assert "ArquivoInvalido" in por_url["corrompida.png"]["erro"]
    assert por_url["nao-existe.jpg"]["erro"] == "HTTP 404"
    assert set(linhas[0]) >= {
        "url",
        "arquivo",
        "bytes",
        "sha256",
        "largura",
        "altura",
        "formato",
        "baixado_em",
        "status",
        "erro",
    }


async def test_deduplicacao_e_deterministica(web: WebFalsa, tmp_path: Path) -> None:
    """A primeira ocorrência na página fica, mesmo que a cópia termine de baixar antes."""
    dados = gerar_imagem("PNG", 50, 50)

    async def lenta(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.05)
        return httpx.Response(200, content=dados, headers={"content-type": "image/png"})

    web.responder(f"{PAGINA}original.png", lenta)
    web.imagem(f"{PAGINA}copia.png", dados)
    destino = tmp_path / "d.zip"
    alvos = [Alvo(url=f"{PAGINA}original.png"), Alvo(url=f"{PAGINA}copia.png")]
    resumo = await servico.baixar(alvos, destino, web.config(respeitar_robots=False), pagina=PAGINA)
    assert (resumo.ok, resumo.duplicadas) == (1, 1)
    _, _, linhas = _ler_zip(destino)
    assert linhas[0]["arquivo"] == "001_original.png"
    assert linhas[1]["status"] == "duplicada" and linhas[1]["duplicada_de"] == "001_original.png"


async def test_modo_pasta(web_galeria: WebFalsa, tmp_path: Path) -> None:
    destino = tmp_path / "pasta"
    resumo = await servico.baixar(
        [Alvo(url=f"{PAGINA}b.png")],
        destino,
        web_galeria.config(respeitar_robots=False),
        pagina=PAGINA,
        modo="pasta",
    )
    assert resumo.ok == 1
    assert sorted(p.name for p in destino.iterdir()) == [
        "001_b.png",
        "manifest.csv",
        "manifest.json",
    ]


async def test_robots_bloqueia_imagem(web_galeria: WebFalsa, tmp_path: Path) -> None:
    web_galeria.responder(
        f"{PAGINA}robots.txt", httpx.Response(200, text="User-agent: *\nDisallow: /b.png\n")
    )
    resumo = await servico.baixar(
        [Alvo(url=f"{PAGINA}a.jpg"), Alvo(url=f"{PAGINA}b.png")],
        tmp_path / "r.zip",
        web_galeria.config(),
        pagina=PAGINA,
    )
    assert (resumo.ok, resumo.bloqueadas_robots) == (1, 1)
    assert web_galeria.chamadas[f"{PAGINA}b.png"] == 0


async def test_limite_total_de_bytes(web_galeria: WebFalsa, tmp_path: Path) -> None:
    config = web_galeria.config(respeitar_robots=False, max_bytes_total=1, concorrencia=1)
    resumo = await servico.baixar(
        [Alvo(url=f"{PAGINA}b.png")], tmp_path / "l.zip", config, pagina=PAGINA
    )
    assert resumo.erros == 1 and resumo.ok == 0


async def test_imagem_por_url_privada_vira_erro_no_manifest(web: WebFalsa, tmp_path: Path) -> None:
    web.hosts_privados["interno.exemplo"] = "10.0.0.7"
    destino = tmp_path / "s.zip"
    resumo = await servico.baixar(
        [Alvo(url="http://interno.exemplo/segredo.png")],
        destino,
        web.config(respeitar_robots=False),
        pagina=PAGINA,
    )
    assert resumo.erros == 1
    _, _, linhas = _ler_zip(destino)
    assert "UrlBloqueada" in linhas[0]["erro"]
    assert web.chamadas["http://interno.exemplo/segredo.png"] == 0


async def test_referer_e_accept_enviados(web_galeria: WebFalsa, tmp_path: Path) -> None:
    await servico.baixar(
        [Alvo(url=f"{PAGINA}b.png")],
        tmp_path / "h.zip",
        web_galeria.config(respeitar_robots=False),
        pagina=PAGINA,
    )
    requisicao = next(r for r in web_galeria.requisicoes if str(r.url).endswith("b.png"))
    assert requisicao.headers["referer"] == PAGINA
    assert "image/" in requisicao.headers["accept"]


# ------------------------------------------------------------------ unidades


def test_validar_imagem_formatos() -> None:
    assert validar_imagem(gerar_imagem("GIF", 10, 20)).formato == "gif"
    info = validar_imagem(gerar_imagem("JPEG", 33, 44))
    assert (info.formato, info.largura, info.altura) == ("jpg", 33, 44)
    svg = validar_imagem(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 150"></svg>')
    assert (svg.largura, svg.altura) == (300, 150)


@pytest.mark.parametrize(
    "dados",
    [
        b"",
        b"GIF89a lixo",
        b'<?xml version="1.0"?><svg><unclosed></svg>',
        b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg>&x;</svg>',
    ],
)
def test_validar_imagem_recusa(dados: bytes) -> None:
    with pytest.raises(ArquivoInvalido):
        validar_imagem(dados)


def test_content_type() -> None:
    validar_content_type("image/webp")
    validar_content_type("application/octet-stream")
    validar_content_type("")
    with pytest.raises(RespostaInvalida):
        validar_content_type("text/html")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Foto de Capa (final)!!", "Foto-de-Capa-final"),
        ("ação_çã", "acao_ca"),
        ("../../etc/passwd", "etc-passwd"),
        ("CON", "_CON"),
        ("lpt1.txt", "_lpt1.txt"),
        ("....", "arquivo"),
        ("x" * 200, "x" * 60),
    ],
)
def test_sanitizar(texto: str, esperado: str) -> None:
    assert sanitizar(texto) == esperado


def test_nome_arquivo() -> None:
    assert nome_arquivo(7, "https://x/img/Foto%20Linda.JPG?w=10", "jpg") == "007_Foto-Linda.jpg"
    assert nome_arquivo(1, "https://x/", "png") == "001_arquivo.png"
    assert nome_arquivo(12, "https://x/a.webp", "png", digitos=4) == "0012_a.png"


def test_status_enum_serializa_como_texto() -> None:
    assert json.dumps({"s": Status.OK}) == '{"s": "ok"}'
