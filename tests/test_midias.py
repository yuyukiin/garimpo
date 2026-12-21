"""Vídeo, áudio, documento e HLS: da extração ao pacote."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import httpx
import pytest

from garimpo.erros import ArquivoInvalido
from garimpo.formatos import Categoria, categoria_de
from garimpo.modelos import Alvo, ItemMidia
from garimpo.nucleo import servico
from garimpo.nucleo.extrator import extrair_midias
from garimpo.nucleo.hls import ler_qualidades, ler_trechos
from garimpo.nucleo.qualidade import Filtro, Qualidade
from garimpo.nucleo.validacao import identificar_arquivo
from tests.conftest import WebFalsa, gerar_imagem

SITE = "https://midia.exemplo/"
PDF = b"%PDF-1.7\n" + b"0" * 500
MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 500
SEGMENTO = b"\x47" + b"\x11" * 187


def _itens(corpo: str) -> list[ItemMidia]:
    return extrair_midias(f"<html><body>{corpo}</body></html>", SITE).itens


def _corpo(
    dados: bytes, tipo: str, cabecalhos: dict[str, str] | None = None, status: int = 200
) -> httpx.Response:
    return httpx.Response(
        status, content=dados, headers={"content-type": tipo, **(cabecalhos or {})}
    )


# ------------------------------------------------------------------ extração


def test_fontes_do_mesmo_video_viram_qualidades() -> None:
    (video,) = [
        i
        for i in _itens(
            """<video poster="/capa.jpg" title="Passeio">
                 <source src="/passeio-1080p.mp4" type="video/mp4">
                 <source src="/passeio-a.mp4" size="480">
                 <source src="/passeio-b.webm" label="720p">
               </video>"""
        )
        if i.categoria is Categoria.VIDEO
    ]
    assert [v.altura for v in video.variantes] == [480, 720, 1080]
    assert video.alt == "Passeio"
    assert video.previa == f"{SITE}capa.jpg"


def test_links_para_documentos_usam_o_texto_como_nome() -> None:
    itens = _itens(
        """<a href="/edital.pdf">Edital <b>completo</b></a>
           <a href="/edital.docx">Edital editável</a>
           <a href="/sobre.html">Sobre</a> <a href="/contato">Contato</a>"""
    )
    assert [(i.alt, i.maior.formato) for i in itens] == [
        ("Edital completo", "pdf"),
        ("Edital editável", "docx"),
    ]
    assert len({i.id for i in itens}) == 2


def test_miniatura_com_link_ganha_a_versao_grande() -> None:
    (foto,) = _itens('<a href="/fotos/1.jpg"><img src="/mini/1.jpg" width="150" alt="Rio"></a>')
    assert foto.maior.url == f"{SITE}fotos/1.jpg"
    assert foto.menor.largura == 150


def test_pagina_de_descricao_nao_conta_como_imagem() -> None:
    (foto,) = _itens('<a href="/wiki/Ficheiro:Rio.jpg"><img src="/mini/rio.jpg"></a>')
    assert len(foto.variantes) == 1


def test_jsonld_audio_embutidos_e_meta() -> None:
    dados = {
        "@graph": [
            {
                "@type": "VideoObject",
                "name": "Aula",
                "contentUrl": "/a.mp4",
                "thumbnailUrl": ["/t.jpg"],
            }
        ]
    }
    html = f"""<html><head><meta property="og:video" content="/clipe-720p.mp4">
      <meta property="og:audio" content="https://player.exemplo/abc">
      <script type="application/ld+json">{json.dumps(dados)}</script>
      <script type="application/ld+json">{{quebrado</script></head>
      <body><audio src="/podcast"></audio><iframe src="/manual.pdf"></iframe></body></html>"""
    por_nome = {i.maior.url.removeprefix(SITE): i for i in extrair_midias(html, SITE).itens}
    assert set(por_nome) == {"clipe-720p.mp4", "a.mp4", "podcast", "manual.pdf"}
    assert (por_nome["a.mp4"].alt, por_nome["a.mp4"].previa) == ("Aula", f"{SITE}t.jpg")
    assert por_nome["podcast"].categoria is Categoria.AUDIO


def test_player_externo_gera_aviso() -> None:
    html = '<iframe src="https://www.youtube.com/embed/x"></iframe>'
    extracao = extrair_midias(html, SITE)
    assert extracao.itens == []
    assert "YouTube" in extracao.avisos[0]


def test_limite_corta_imagens_antes_de_documentos() -> None:
    fotos = "".join(f'<img src="/{n}.jpg">' for n in range(5))
    extracao = extrair_midias(f'{fotos}<a href="/edital.pdf">Edital</a>', SITE, max_itens=3)
    assert [i.categoria for i in extracao.itens].count(Categoria.IMAGEM) == 2
    assert extracao.itens[-1].categoria is Categoria.DOCUMENTO


# ------------------------------------------------------------------ assinatura


@pytest.mark.parametrize(
    ("inicio", "esperado", "formato"),
    [
        (PDF, "pdf", "pdf"),
        (b"PK\x03\x04resto", "docx", "docx"),
        (MP4, "webm", "mp4"),
        (b"a;b\n1;2", "csv", "csv"),
        (b"\xff\xfb\x90\x00", "mp3", "mp3"),
    ],
)
def test_identificar_arquivo(inicio: bytes, esperado: str, formato: str) -> None:
    assert identificar_arquivo(inicio, esperado).formato == formato


@pytest.mark.parametrize("inicio", [b"", b"<!DOCTYPE html><html>", b"texto qualquer"])
def test_identificar_recusa_conteudo_errado(inicio: bytes) -> None:
    with pytest.raises(ArquivoInvalido):
        identificar_arquivo(inicio, "pdf")


def test_catalogo_de_formatos() -> None:
    assert categoria_de("xlsx") is Categoria.DOCUMENTO
    assert categoria_de(None) is Categoria.IMAGEM


# ------------------------------------------------------------------ HLS

MESTRE = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720,CODECS="avc1,mp4a"
alta/lista.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360
baixa/lista.m3u8
"""
LISTA = "#EXTM3U\n#EXTINF:4,\n1.ts\n#EXTINF:4,\n2.ts\n#EXT-X-ENDLIST\n"


def test_qualidades_da_playlist_mestre() -> None:
    qualidades = ler_qualidades(MESTRE, f"{SITE}v/mestre.m3u8")
    assert [(q.altura, q.url) for q in qualidades] == [
        (360, f"{SITE}v/baixa/lista.m3u8"),
        (720, f"{SITE}v/alta/lista.m3u8"),
    ]


def test_trechos_com_faixa_de_bytes_continuam_do_anterior() -> None:
    playlist = ler_trechos(
        '#EXTM3U\n#EXT-X-MAP:URI="i.mp4"\n#EXT-X-BYTERANGE:100@10\na.mp4\n'
        "#EXT-X-BYTERANGE:50\na.mp4\n#EXT-X-ENDLIST",
        SITE,
    )
    assert playlist.fragmentado
    assert [t.headers.get("Range") for t in playlist.trechos] == [
        None,
        "bytes=10-109",
        "bytes=110-159",
    ]


@pytest.mark.parametrize(
    ("texto", "motivo"),
    [
        ('#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="k"\n1.ts\n#EXT-X-ENDLIST', "criptografia"),
        ("#EXTM3U\n1.ts\n", "ao vivo"),
        ("<html>", "playlist"),
    ],
)
def test_hls_recusa_protegido_e_ao_vivo(texto: str, motivo: str) -> None:
    with pytest.raises(ArquivoInvalido, match=motivo):
        ler_trechos(texto, SITE)


# ------------------------------------------------------------------ ponta a ponta


@pytest.fixture
def site(web: WebFalsa) -> WebFalsa:
    web.html(
        SITE,
        """<title>Mídias</title><img src="/foto.png"><a href="/edital.pdf">Edital</a>
           <a href="/falso.pdf">Falso</a>
           <video src="/v/mestre.m3u8"></video><video src="/curta.mp4"></video>""",
    )
    web.responder(f"{SITE}robots.txt", httpx.Response(200, text="User-agent: *\nAllow: /\n"))
    web.imagem(f"{SITE}foto.png", gerar_imagem())
    web.responder(f"{SITE}edital.pdf", _corpo(PDF, "application/pdf"))
    web.html(f"{SITE}falso.pdf", "<!doctype html><p>faça login</p>")
    web.responder(f"{SITE}curta.mp4", _corpo(MP4, "video/mp4"))
    web.responder(f"{SITE}v/mestre.m3u8", _corpo(MESTRE.encode(), "application/x-mpegurl"))
    for pasta in ("alta", "baixa"):
        web.responder(f"{SITE}v/{pasta}/lista.m3u8", _corpo(LISTA.encode(), "text/plain"))
    web.responder(f"{SITE}v/alta/1.ts", _corpo(SEGMENTO, "video/mp2t"))
    web.responder(f"{SITE}v/alta/2.ts", _corpo(SEGMENTO * 2, "video/mp2t"))
    return web


async def test_garimpar_todas_as_midias(site: WebFalsa, tmp_path: Path) -> None:
    destino = tmp_path / "saida.zip"
    resultado = await servico.garimpar(SITE, destino, site.config())

    with zipfile.ZipFile(destino) as pacote:
        manifest = json.loads(pacote.read("manifest.json"))
        por_url = {r["url"].removeprefix(SITE): r for r in manifest["arquivos"]}
        assert {u: r["status"] for u, r in por_url.items()} == {
            "foto.png": "ok",
            "edital.pdf": "ok",
            "falso.pdf": "erro",
            "v/alta/lista.m3u8": "ok",
            "curta.mp4": "ok",
        }
        assert pacote.read(por_url["edital.pdf"]["arquivo"]) == PDF
        video = por_url["v/alta/lista.m3u8"]
        assert (video["categoria"], video["formato"]) == ("video", "ts")
        assert pacote.read(video["arquivo"]) == SEGMENTO * 3
    tamanhos = {i.maior.url: i.maior.bytes for i in resultado.varredura.itens}
    assert tamanhos[f"{SITE}edital.pdf"] == len(PDF)


async def test_filtro_por_categoria(site: WebFalsa, tmp_path: Path) -> None:
    resultado = await servico.garimpar(
        SITE,
        tmp_path / "docs.zip",
        site.config(),
        filtro=Filtro.criar(min_largura=9999, categorias=[Categoria.DOCUMENTO]),
    )
    assert {a.formato for a in resultado.alvos} == {"pdf"}


async def test_qualidade_minima_do_hls(site: WebFalsa, tmp_path: Path) -> None:
    resultado = await servico.garimpar(
        SITE, tmp_path / "v.zip", site.config(), qualidade=Qualidade.MIN
    )
    assert f"{SITE}v/baixa/lista.m3u8" in {a.url for a in resultado.alvos}


async def test_limite_de_tamanho_vale_para_midia(site: WebFalsa, tmp_path: Path) -> None:
    resumo = await servico.baixar(
        [Alvo(url=f"{SITE}edital.pdf")],
        tmp_path / "a.zip",
        site.config(max_bytes_midia=100),
        pagina=SITE,
    )
    assert (resumo.ok, resumo.erros) == (0, 1)


async def test_link_direto_para_um_arquivo(site: WebFalsa) -> None:
    resultado = await servico.varrer(f"{SITE}edital.pdf", site.config())
    (item,) = resultado.itens
    assert (item.categoria, item.alt, item.maior.bytes) == (Categoria.DOCUMENTO, "edital", len(PDF))


async def test_link_direto_maior_que_o_limite_da_pagina(site: WebFalsa) -> None:
    resultado = await servico.varrer(f"{SITE}edital.pdf", site.config(max_bytes_pagina=50))
    assert resultado.itens[0].maior.formato == "pdf"


async def test_link_de_foto_que_abre_pagina_e_descartado(web: WebFalsa) -> None:
    web.html(SITE, '<a href="/ver/1.jpg"><img src="/mini/1.jpg"></a>')
    web.html(f"{SITE}ver/1.jpg", "<html>galeria</html>")
    (item,) = (await servico.varrer(SITE, web.config())).itens
    assert [v.url for v in item.variantes] == [f"{SITE}mini/1.jpg"]
