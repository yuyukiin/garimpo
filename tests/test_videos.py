"""Extrator simulado, rede de teste e remux real de arquivos gerados no teste."""

import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from imageio_ffmpeg import get_ffmpeg_exe

from garimpo.erros import UrlInvalida
from garimpo.interfaces.api import criar_app
from garimpo.nucleo import videos
from tests.conftest import WebFalsa

PAGINA = "https://www.youtube.com/watch?v=abcdefghijk"
CDN = "https://media.googlevideo.com/"


@pytest.mark.parametrize(
    "url",
    [
        "https://youtu.be/abcdefghijk?t=2",
        PAGINA + "&list=abc",
        "https://m.youtube.com/shorts/abcdefghijk",
        "https://www.youtube-nocookie.com/embed/abcdefghijk",
    ],
)
def test_normaliza(url: str) -> None:
    assert videos.canonica(url) == PAGINA


def test_vimeo() -> None:
    assert videos.canonica("https://player.vimeo.com/video/1234") == "https://vimeo.com/1234"


@pytest.mark.parametrize(
    "url",
    [
        "https://youtube.com.evil.example/watch?v=abcdefghijk",
        "https://www.youtube.com@localhost/watch?v=abcdefghijk",
        "http://youtu.be/abc",
        "https://youtube.com/playlist?list=abc",
        "https://vimeo.com:81/123",
    ],
)
def test_bloqueia(url: str) -> None:
    with pytest.raises(UrlInvalida):
        videos.canonica(url)


def faixa(nome: str, altura: int, tamanho: int, **dados: Any) -> dict[str, Any]:
    return {
        "url": CDN + nome,
        "protocol": "https",
        "height": altura,
        "filesize": tamanho,
        "ext": "mp4" if altura else "m4a",
        "vcodec": "avc1" if altura else "none",
        "acodec": "none" if altura else "mp4a",
    } | dados


def test_escolhe_original_e_filtra_drm() -> None:
    lista = videos._versoes(
        {
            "formats": [
                faixa("a", 0, 20, language="pt-BR", language_preference=10),
                faixa("b", 0, 20, language="en", abr=300),
                faixa("v", 1920, 60, width=1080),
                faixa("c", 720, 200),
                faixa("d", 480, 80, has_drm=True),
                faixa("e", 360, 20, url="https://googlevideo.com.exemplo.org/1"),
                faixa("f", 240, 20, protocol="m3u8_native"),
            ]
        },
        100,
    )
    assert set(lista) == {1080, 720}
    assert lista[1080].descrever(100)["idioma"] == "pt-BR"
    assert lista[1080].tamanho == 80
    assert not lista[720].descrever(100)["disponivel"]


def test_catalogo_e_mp4(web: WebFalsa, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ffmpeg = get_ffmpeg_exe()

    def gerar(nome: str, fonte: str, codec: str) -> bytes:
        arq = tmp_path / nome
        subprocess.run(
            [ffmpeg, "-v", "error", "-f", "lavfi", "-i", fonte, "-t", "0.5", "-c", codec, str(arq)],
            check=True,
        )
        return arq.read_bytes()

    imagem = gerar("teste.mp4", "color=black:size=640x360", "mpeg4")
    som = gerar("teste.m4a", "sine=frequency=440", "aac")
    web.imagem(CDN + "video", imagem, "video/mp4")
    web.imagem(CDN + "som", som, "audio/mp4")
    chamadas = []

    async def consultar(pagina: str) -> dict[str, Any]:
        chamadas.append(pagina)
        return {
            "title": "Teste",
            "formats": [
                faixa("video", 360, len(imagem)),
                faixa("som", 0, len(som)),
                faixa("grande", 720, 500000),
            ],
        }

    monkeypatch.setattr(videos, "_consultar", consultar)
    with TestClient(criar_app(web.config(publico=True, max_bytes_midia=100000))) as app:
        dados = {"url": PAGINA}
        r = app.post("/api/videos", json=dados)
        assert r.status_code == 200
        assert CDN not in r.text
        assert [v["resolucao"] for v in r.json()["versoes"]] == [720, 360]
        for p, status in [(720, 413), (1080, 422), (360, 200)]:
            r = app.post("/api/videos/baixar", json=dados | {"resolucao": p})
            assert r.status_code == status
        assert chamadas == [PAGINA]
        assert r.headers["content-type"] == "video/mp4"
        assert "360p.mp4" in r.headers["content-disposition"]
        saida = tmp_path / "pronto.mp4"
        saida.write_bytes(r.content)
        info = subprocess.run(
            [ffmpeg, "-i", str(saida), "-map", "0:a", "-map", "0:v", "-f", "null", "-"],
            capture_output=True,
            check=True,
        )
        assert b"640x360" in info.stderr and b"Audio: aac" in info.stderr


def test_respeita_robots(web: WebFalsa) -> None:
    web.responder(
        "https://www.youtube.com/robots.txt",
        httpx.Response(200, text="User-agent: *\nDisallow: /watch\n"),
    )
    with TestClient(criar_app(web.config(publico=True))) as app:
        assert app.post("/api/videos", json={"url": PAGINA}).status_code == 403
        assert (
            app.post("/api/videos/baixar", json={"url": PAGINA, "resolucao": 360}).status_code
            == 403
        )


async def test_429(monkeypatch: pytest.MonkeyPatch) -> None:
    async def recusar(*args: str, prazo: int) -> tuple[int, bytes, bytes]:
        return 1, b"", b"HTTP Error 429: Too Many Requests"

    monkeypatch.setattr(videos, "_executar", recusar)
    with pytest.raises(videos.LimiteExcedido):
        await videos._consultar(PAGINA)


@pytest.mark.parametrize("truncado", [False, True])
async def test_faixas_por_partes(
    web: WebFalsa, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, truncado: bool
) -> None:
    dados = b"\x00\x00\x00\x10ftypisom" + bytes(25)
    monkeypatch.setattr(videos, "BLOCO", 16)

    def responder(req: httpx.Request) -> httpx.Response:
        inicio, fim = map(int, req.headers["Range"].removeprefix("bytes=").split("-"))
        intervalo = f"bytes {0 if truncado else inicio}-{fim}/{len(dados)}"
        return httpx.Response(
            206,
            content=dados[inicio : fim + 1],
            headers={"Content-Range": intervalo, "Content-Type": "video/mp4"},
        )

    web.responder(CDN + "partes", responder)
    versao = videos.Versao(720, 30, "H.264", (videos.Faixa(CDN + "partes", len(dados), "", "pt"),))
    if truncado:
        with pytest.raises(videos.RespostaInvalida):
            await videos.preparar(versao, tmp_path, web.config())
    else:
        pronto = await videos.preparar(versao, tmp_path, web.config())
        assert pronto.read_bytes() == dados
        assert web.chamadas[CDN + "partes"] == 3
