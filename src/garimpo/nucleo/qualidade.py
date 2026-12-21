"""Filtros e escolha da variante de cada item.

Ordem das operações (a mesma usada no front-end):

1. o :class:`Filtro` descarta as variantes que **sabidamente** não passam
   (largura/altura conhecida abaixo do mínimo, formato conhecido fora da lista);
2. itens sem nenhuma variante restante somem;
3. entre as que sobraram, a :class:`Qualidade` escolhe a maior, a mediana ou a menor.

Variantes com medida ou formato desconhecido passam no pré-filtro e são conferidas de
novo depois do download, com os valores reais lidos pelo Pillow.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from garimpo.formatos import FORMATOS_SUPORTADOS, Categoria, categoria_de
from garimpo.modelos import Alvo, ItemMidia, Variante

_SINONIMOS = {"jpeg": "jpg", "jpe": "jpg", "tif": "tiff"}


class Qualidade(StrEnum):
    MAX = "max"
    MEDIA = "media"
    MIN = "min"


@dataclass(frozen=True, slots=True)
class Filtro:
    min_largura: int = 0
    min_altura: int = 0
    tipos: frozenset[str] | None = None
    categorias: frozenset[Categoria] | None = None

    @classmethod
    def criar(
        cls,
        min_largura: int = 0,
        min_altura: int = 0,
        tipos: Iterable[str] | None = None,
        categorias: Iterable[Categoria] | None = None,
    ) -> Filtro:
        return cls(
            max(0, min_largura),
            max(0, min_altura),
            normalizar_tipos(tipos),
            frozenset(categorias or ()) or None,
        )

    @property
    def ativo(self) -> bool:
        return bool(self.min_largura or self.min_altura or self.tipos or self.categorias)

    def aceita_variante(self, variante: Variante) -> bool:
        return self.aceita_medidas(variante.largura, variante.altura, variante.formato)

    def aceita_medidas(self, largura: int | None, altura: int | None, formato: str | None) -> bool:
        """Desconhecido passa; só reprova o que se sabe que está fora.

        As medidas mínimas existem para esconder ícone e pixel de rastreio: só valem para imagem.
        """
        categoria = categoria_de(formato)
        if self.categorias and categoria not in self.categorias:
            return False
        if categoria is Categoria.IMAGEM:
            if largura is not None and largura < self.min_largura:
                return False
            if altura is not None and altura < self.min_altura:
                return False
        return not (self.tipos and formato and formato not in self.tipos)

    def motivo_reprovacao(
        self, largura: int | None, altura: int | None, formato: str | None
    ) -> str:
        categoria = categoria_de(formato)
        if self.categorias and categoria not in self.categorias:
            return f"categoria {categoria.value} não escolhida"
        if largura is not None and largura < self.min_largura:
            return f"largura {largura}px < mínimo {self.min_largura}px"
        if altura is not None and altura < self.min_altura:
            return f"altura {altura}px < mínimo {self.min_altura}px"
        return f"formato {formato} fora de {sorted(self.tipos or [])}"


def normalizar_tipos(tipos: Iterable[str] | None) -> frozenset[str] | None:
    if tipos is None:
        return None
    normalizados: set[str] = set()
    for bruto in tipos:
        for parte in bruto.split(","):
            tipo = parte.strip().lower().lstrip(".")
            if not tipo:
                continue
            tipo = _SINONIMOS.get(tipo, tipo)
            if tipo not in FORMATOS_SUPORTADOS:
                raise ValueError(
                    f"tipo desconhecido: {parte.strip()!r} (use {', '.join(FORMATOS_SUPORTADOS)})"
                )
            normalizados.add(tipo)
    return frozenset(normalizados) or None


def escolher_variante(
    item: ItemMidia, qualidade: Qualidade, filtro: Filtro | None = None
) -> Variante | None:
    """Variante escolhida para o item, ou ``None`` se o filtro eliminou todas."""
    candidatas = [v for v in item.variantes if filtro is None or filtro.aceita_variante(v)]
    if not candidatas:
        return None
    match qualidade:
        case Qualidade.MAX:
            return candidatas[-1]
        case Qualidade.MIN:
            return candidatas[0]
        case Qualidade.MEDIA:
            return candidatas[(len(candidatas) - 1) // 2]


def selecionar_alvos(
    itens: Iterable[ItemMidia], qualidade: Qualidade, filtro: Filtro | None = None
) -> list[Alvo]:
    """Transforma itens em alvos de download, um por item."""
    alvos: list[Alvo] = []
    for item in itens:
        variante = escolher_variante(item, qualidade, filtro)
        if variante is not None:
            alvos.append(
                Alvo(
                    url=variante.url,
                    item_id=item.id,
                    origem=variante.origem.value,
                    alt=item.alt,
                    formato=variante.formato,
                )
            )
    return alvos
