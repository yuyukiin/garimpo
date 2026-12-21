from __future__ import annotations

import pytest

from garimpo.nucleo.srcset import analisar_srcset
from garimpo.nucleo.urls import (
    chave_canonica,
    formato_por_mime,
    formato_por_url,
    normalizar_url_entrada,
    resolver_url,
)


class TestSrcset:
    def test_descritores_de_largura(self) -> None:
        candidatos = analisar_srcset("a-320.jpg 320w, a-640.jpg 640w,a-1280.jpg 1280w")
        assert [(c.url, c.largura) for c in candidatos] == [
            ("a-320.jpg", 320),
            ("a-640.jpg", 640),
            ("a-1280.jpg", 1280),
        ]

    def test_descritores_de_densidade_e_sem_descritor(self) -> None:
        candidatos = analisar_srcset("a.jpg, a@2x.jpg 2x, a@1.5x.jpg 1.5x")
        assert [(c.url, c.densidade) for c in candidatos] == [
            ("a.jpg", None),
            ("a@2x.jpg", 2.0),
            ("a@1.5x.jpg", 1.5),
        ]

    def test_url_com_virgula_nao_quebra(self) -> None:
        candidatos = analisar_srcset(
            "https://cdn/upload/w_300,h_200/f.jpg 300w, https://cdn/upload/w_600,h_400/f.jpg 600w"
        )
        assert [c.url for c in candidatos] == [
            "https://cdn/upload/w_300,h_200/f.jpg",
            "https://cdn/upload/w_600,h_400/f.jpg",
        ]
        assert [c.largura for c in candidatos] == [300, 600]

    def test_espacos_quebras_e_virgulas_sobrando(self) -> None:
        candidatos = analisar_srcset("\n   a.jpg   100w ,\n\n  b.jpg 200w,, ")
        assert [(c.url, c.largura) for c in candidatos] == [("a.jpg", 100), ("b.jpg", 200)]

    @pytest.mark.parametrize("valor", [None, "", "   ", ",,,"])
    def test_vazio(self, valor: str | None) -> None:
        assert analisar_srcset(valor) == []

    def test_descritor_invalido_e_ignorado(self) -> None:
        (candidato,) = analisar_srcset("a.jpg grande")
        assert candidato.url == "a.jpg"
        assert candidato.largura is None and candidato.densidade is None


class TestUrls:
    @pytest.mark.parametrize(
        ("bruta", "esperada"),
        [
            ("img/a.jpg", "https://site.exemplo/pasta/img/a.jpg"),
            ("/a.jpg", "https://site.exemplo/a.jpg"),
            ("../a.jpg", "https://site.exemplo/a.jpg"),
            ("//cdn.exemplo/a.jpg", "https://cdn.exemplo/a.jpg"),
            ("HTTPS://CDN.Exemplo/A.jpg#x", "https://cdn.exemplo/A.jpg"),
            ("  /a.jpg?w=10  ", "https://site.exemplo/a.jpg?w=10"),
        ],
    )
    def test_resolve_relativas(self, bruta: str, esperada: str) -> None:
        assert resolver_url(bruta, "https://site.exemplo/pasta/pagina.html") == esperada

    @pytest.mark.parametrize(
        "bruta",
        [
            "data:image/png;base64,AAAA",
            "javascript:alert(1)",
            "ftp://x/a.jpg",
            "blob:abc",
            "",
            "#topo",
            None,
        ],
    )
    def test_descarta_esquemas_nao_web(self, bruta: str | None) -> None:
        assert resolver_url(bruta, "https://site.exemplo/") is None

    @pytest.mark.parametrize(
        ("url", "formato"),
        [
            ("https://x/a.JPEG", "jpg"),
            ("https://x/a.webp?v=2", "webp"),
            ("https://x/imagem?fm=avif&w=10", "avif"),
            ("https://x/a.svg", "svg"),
            ("https://x/sem-extensao", None),
        ],
    )
    def test_formato_por_url(self, url: str, formato: str | None) -> None:
        assert formato_por_url(url) == formato

    def test_formato_por_mime(self) -> None:
        assert formato_por_mime("image/svg+xml; charset=utf-8") == "svg"
        assert formato_por_mime("image/vnd.microsoft.icon") == "ico"
        assert formato_por_mime("text/html") is None

    @pytest.mark.parametrize(
        "variantes",
        [
            [
                "https://x/img/foto-300x200.jpg",
                "https://x/img/foto-1024x683.jpg",
                "https://x/img/foto.jpg",
            ],
            ["https://x/img/foto.jpg?w=300&v=1", "https://x/img/foto.webp?v=1&width=1200"],
            ["https://x/img/foto@2x.png", "https://x/img/foto.png", "https://x/img/foto_640w.png"],
        ],
    )
    def test_chave_canonica_agrupa_variantes(self, variantes: list[str]) -> None:
        assert len({chave_canonica(v) for v in variantes}) == 1

    def test_chave_canonica_separa_imagens_diferentes(self) -> None:
        assert chave_canonica("https://x/avatar.png?user=1") != chave_canonica(
            "https://x/avatar.png?user=2"
        )
        assert chave_canonica("https://x/a/foto.jpg") != chave_canonica("https://x/b/foto.jpg")
        assert chave_canonica("https://x/foto-1.jpg") != chave_canonica("https://x/foto-2.jpg")

    def test_normalizar_url_entrada(self) -> None:
        assert normalizar_url_entrada("  exemplo.com/a ") == "https://exemplo.com/a"
        assert normalizar_url_entrada("http://exemplo.com") == "http://exemplo.com"
