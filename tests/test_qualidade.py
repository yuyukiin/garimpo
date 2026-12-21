from __future__ import annotations

import pytest

from garimpo.modelos import ItemMidia, Origem, Variante
from garimpo.nucleo.qualidade import (
    Filtro,
    Qualidade,
    escolher_variante,
    normalizar_tipos,
    selecionar_alvos,
)


def _item(*larguras: int | None, formatos: list[str] | None = None) -> ItemMidia:
    formatos = formatos or ["jpg"] * len(larguras)
    variantes = [
        Variante(url=f"https://x/{i}.{f}", origem=Origem.SRCSET, largura=w, formato=f)
        for i, (w, f) in enumerate(zip(larguras, formatos, strict=True))
    ]
    variantes.sort(key=Variante.chave_ordenacao)
    return ItemMidia(id="abc", variantes=variantes, alt="alt")


@pytest.mark.parametrize(
    ("qualidade", "esperada"),
    [(Qualidade.MAX, 1280), (Qualidade.MEDIA, 640), (Qualidade.MIN, 320)],
)
def test_escolha_por_qualidade(qualidade: Qualidade, esperada: int) -> None:
    variante = escolher_variante(_item(320, 640, 1280), qualidade)
    assert variante is not None and variante.largura == esperada


def test_media_com_numero_par_pega_a_mediana_inferior() -> None:
    variante = escolher_variante(_item(100, 200, 300, 400), Qualidade.MEDIA)
    assert variante is not None and variante.largura == 200


def test_largura_desconhecida_fica_como_menor() -> None:
    item = _item(None, 640)
    assert item.menor.largura is None
    assert escolher_variante(item, Qualidade.MAX).largura == 640  # type: ignore[union-attr]


def test_filtro_remove_variantes_pequenas_antes_de_escolher() -> None:
    filtro = Filtro.criar(min_largura=500)
    variante = escolher_variante(_item(320, 640, 1280), Qualidade.MIN, filtro)
    assert variante is not None and variante.largura == 640


def test_filtro_elimina_item_sem_variantes_validas() -> None:
    assert escolher_variante(_item(1, 16), Qualidade.MAX, Filtro.criar(min_largura=100)) is None


def test_desconhecido_passa_no_prefiltro() -> None:
    variante = escolher_variante(_item(None), Qualidade.MAX, Filtro.criar(min_largura=100))
    assert variante is not None


def test_filtro_de_tipo() -> None:
    item = _item(800, 1600, formatos=["webp", "png"])
    filtro = Filtro.criar(tipos=["webp"])
    variante = escolher_variante(item, Qualidade.MAX, filtro)
    assert variante is not None and variante.formato == "webp"


def test_aceita_medidas_reais() -> None:
    filtro = Filtro.criar(min_largura=200, min_altura=100, tipos=["jpg", "png"])
    assert filtro.aceita_medidas(200, 100, "jpg")
    assert not filtro.aceita_medidas(199, 100, "jpg")
    assert not filtro.aceita_medidas(300, 99, "png")
    assert not filtro.aceita_medidas(300, 300, "gif")
    assert "largura 10px" in filtro.motivo_reprovacao(10, 10, "jpg")


def test_normalizar_tipos() -> None:
    assert normalizar_tipos(["JPEG, .png", "webp"]) == frozenset({"jpg", "png", "webp"})
    assert normalizar_tipos(None) is None
    assert normalizar_tipos([" , "]) is None
    with pytest.raises(ValueError, match="tipo desconhecido"):
        normalizar_tipos(["exe"])


def test_selecionar_alvos_um_por_item() -> None:
    itens = [_item(320, 640), _item(1, 1), _item(2000)]
    alvos = selecionar_alvos(itens, Qualidade.MAX, Filtro.criar(min_largura=100))
    assert [a.url for a in alvos] == ["https://x/1.jpg", "https://x/0.jpg"]
    assert all(a.item_id == "abc" and a.origem == "srcset" for a in alvos)
