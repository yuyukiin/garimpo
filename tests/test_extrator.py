from __future__ import annotations

import pytest

from garimpo.modelos import ItemMidia
from garimpo.nucleo.extrator import extrair_midias

URL = "https://loja.exemplo/produtos/cuias.html"


@pytest.fixture
def itens(html_completo: str) -> list[ItemMidia]:
    return extrair_midias(html_completo, URL).itens


def _por_nome(itens: list[ItemMidia], trecho: str) -> ItemMidia:
    encontrados = [i for i in itens if any(trecho in v.url for v in i.variantes)]
    assert len(encontrados) == 1, f"esperava 1 item com {trecho!r}, achei {len(encontrados)}"
    return encontrados[0]


def test_total_de_itens_e_titulo(html_completo: str) -> None:
    extracao = extrair_midias(html_completo, URL)
    assert extracao.titulo == "Loja Exemplo · Cuias artesanais"
    assert len(extracao.itens) == 14


def test_picture_srcset_e_og_viram_um_item_com_variantes_ordenadas(itens: list[ItemMidia]) -> None:
    capa = _por_nome(itens, "capa-")
    assert capa.alt == "Cuia de porongo"
    assert set(capa.origens) == {"img", "srcset", "picture", "og"}
    assert [v.largura for v in capa.variantes] == [600, 600, 1200, 1200]
    assert capa.maior.largura == 1200
    formatos = {v.url.rsplit(".", 1)[-1]: v.formato for v in capa.variantes}
    assert formatos == {"jpg": "jpg", "webp": "webp"}
    og = next(v for v in capa.variantes if v.url.endswith("capa-1200x630.jpg"))
    assert (og.largura, og.altura) == (1200, 630)
    # srcset só informa a largura; a altura sai da proporção do og:image
    assert [v.altura for v in capa.variantes] == [315, 315, 630, 630]


def test_densidade_x_vira_largura_estimada_e_url_com_virgula_intacta(
    itens: list[ItemMidia],
) -> None:
    bomba = _por_nome(itens, "bomba")
    assert [v.url for v in bomba.variantes] == [
        "https://res.cdn.exemplo/upload/w_200,h_200/bomba.jpg",
        "https://res.cdn.exemplo/upload/w_400,h_400/bomba-2x.jpg",
    ]
    assert [v.largura for v in bomba.variantes] == [200, 400]


def test_lazy_load_ignora_placeholder_data_uri(itens: list[ItemMidia]) -> None:
    erva = _por_nome(itens, "erva-mate")
    urls = [v.url for v in erva.variantes]
    assert not any(u.startswith("data:") for u in urls)
    assert urls == [
        "https://loja.exemplo/produtos/erva-mate.png",
        "https://loja.exemplo/produtos/erva-mate-320w.png",
        "https://loja.exemplo/produtos/erva-mate-800w.png",
    ]
    assert erva.origens == ["lazy"]


def test_base_href_relativas_e_deduplicacao(itens: list[ItemMidia]) -> None:
    garrafa = _por_nome(itens, "garrafa-termica")
    assert [v.url for v in garrafa.variantes] == [
        "https://loja.exemplo/galeria/garrafa-termica.jpg"
    ]
    assert garrafa.alt == "Garrafa térmica"


def test_pixel_de_rastreio_tem_medida_1x1(itens: list[ItemMidia]) -> None:
    pixel = _por_nome(itens, "track.exemplo")
    assert (pixel.maior.largura, pixel.maior.altura) == (1, 1)


def test_css_inline_e_bloco_style_sem_fontes(itens: list[ItemMidia]) -> None:
    banner = _por_nome(itens, "banner-promo")
    assert banner.origens == ["css"]
    assert banner.alt == "Promoção de verão"
    _por_nome(itens, "fundo-pampa.webp")
    assert not any("woff2" in v.url for i in itens for v in i.variantes)


def test_poster_twitter_svg(itens: list[ItemMidia]) -> None:
    assert _por_nome(itens, "video-capa").origens == ["poster"]
    assert (
        _por_nome(itens, "social-card").maior.url == "https://loja.exemplo/static/social-card.png"
    )
    assert _por_nome(itens, "logo.svg").maior.formato == "svg"


def test_icones_de_tamanhos_diferentes_viram_variantes(itens: list[ItemMidia]) -> None:
    favicon = _por_nome(itens, "favicon-")
    assert [v.largura for v in favicon.variantes] == [16, 32]
    apple = _por_nome(itens, "apple-touch-icon")
    assert (apple.maior.largura, apple.maior.altura) == (180, 180)


def test_esquemas_invalidos_sao_ignorados(itens: list[ItemMidia]) -> None:
    todas = [v.url for i in itens for v in i.variantes]
    assert all(u.startswith("https://") for u in todas)
    assert not any("ftp" in u or "javascript" in u for u in todas)


def test_alt_normaliza_espacos(itens: list[ItemMidia]) -> None:
    assert _por_nome(itens, "cuia-gaucha").alt == "Cuia gaúcha tradicional"
    assert _por_nome(itens, "cuia-gaucha").maior.formato == "jpg"


def test_ordem_conteudo_antes_de_metadados(itens: list[ItemMidia]) -> None:
    assert "capa-" in itens[0].maior.url
    assert "apple-touch-icon" in itens[-1].maior.url


def test_ids_sao_estaveis(html_completo: str) -> None:
    ids_1 = [i.id for i in extrair_midias(html_completo, URL).itens]
    ids_2 = [i.id for i in extrair_midias(html_completo, URL).itens]
    assert ids_1 == ids_2
    assert len(set(ids_1)) == len(ids_1)


def test_limite_de_itens_gera_aviso(html_completo: str) -> None:
    extracao = extrair_midias(html_completo, URL, max_itens=3)
    assert len(extracao.itens) == 3
    assert "o limite é 3" in extracao.avisos[0]


def test_html_bytes_com_encoding_declarado() -> None:
    html = '<html><body><img src="/ç.jpg" alt="ação"></body></html>'.encode("latin-1")
    (item,) = extrair_midias(html, "https://x.exemplo/", encoding="latin-1").itens
    assert item.alt == "ação"


def test_pagina_sem_imagens() -> None:
    extracao = extrair_midias("<html><body><p>nada</p></body></html>", "https://x.exemplo/")
    assert extracao.itens == []


def test_html_bytes_detecta_meta_charset_sem_header() -> None:
    html = '<html><head><meta charset="windows-1252"></head><body><img src="/a.jpg" alt="pão"></body></html>'
    (item,) = extrair_midias(html.encode("cp1252"), "https://x.exemplo/").itens
    assert item.alt == "pão"


def test_charset_desconhecido_no_header_cai_na_deteccao() -> None:
    html = '<html><body><img src="/a.jpg" alt="ação"></body></html>'.encode()
    (item,) = extrair_midias(html, "https://x.exemplo/", encoding="charset-que-nao-existe").itens
    assert item.alt == "ação"


def test_midia_citada_nos_dados_embutidos_do_site() -> None:
    html = r"""
    <script id="__NEXT_DATA__" type="application/json">
      {"capa": "https:\/\/cdn.exemplo.com\/capa.jpg?a=1\u0026b=2", "video": "\u002Fmidia\u002Ffilme-720p.mp4",
       "config": "/config.json", "rota": "/sobre"}
    </script>
    <script>self.__next_f.push([1, "{\"foto\":\"/fotos/mar.webp\"}"]); x = `/img/${nome}.png`</script>
    <script src="/app.js"></script>
    """
    itens = extrair_midias(html, "https://exemplo.com/").itens
    assert [i.variantes[0].url for i in itens] == [
        "https://cdn.exemplo.com/capa.jpg?a=1&b=2",
        "https://exemplo.com/midia/filme-720p.mp4",
        "https://exemplo.com/fotos/mar.webp",
    ]
    assert all(i.origens == ["script"] for i in itens)
