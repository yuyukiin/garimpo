"""Parser de ``srcset`` seguindo o algoritmo do WHATWG.

Um ``split(",")`` ingênuo quebra URLs que têm vírgula (comuns em CDNs como
``/upload/w_300,h_200/foto.jpg``). Aqui a URL vai até o primeiro espaço e só depois
os descritores são lidos até a próxima vírgula fora de parênteses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_DESCRITOR_LARGURA = re.compile(r"^(\d+)w$", re.IGNORECASE)
_DESCRITOR_ALTURA = re.compile(r"^(\d+)h$", re.IGNORECASE)
_DESCRITOR_DENSIDADE = re.compile(r"^(\d*\.?\d+)x$", re.IGNORECASE)


@dataclass(slots=True, frozen=True)
class CandidatoSrcset:
    url: str
    largura: int | None = None
    altura: int | None = None
    densidade: float | None = None
    descritor: str | None = None


def analisar_srcset(valor: str | None) -> list[CandidatoSrcset]:
    """Converte um atributo ``srcset`` em candidatos estruturados."""
    if not valor:
        return []

    candidatos: list[CandidatoSrcset] = []
    i, n = 0, len(valor)
    while i < n:
        while i < n and (valor[i].isspace() or valor[i] == ","):
            i += 1
        if i >= n:
            break

        inicio = i
        while i < n and not valor[i].isspace():
            i += 1
        url = valor[inicio:i]

        descritor = ""
        if url.endswith(","):
            url = url.rstrip(",")
        else:
            inicio = i
            profundidade = 0
            while i < n:
                caractere = valor[i]
                if caractere == "(":
                    profundidade += 1
                elif caractere == ")":
                    profundidade = max(0, profundidade - 1)
                elif caractere == "," and profundidade == 0:
                    break
                i += 1
            descritor = valor[inicio:i].strip()
            i += 1  # pula a vírgula

        if url:
            candidatos.append(_interpretar(url, descritor))
    return candidatos


def _interpretar(url: str, descritor: str) -> CandidatoSrcset:
    largura: int | None = None
    altura: int | None = None
    densidade: float | None = None
    for token in descritor.split():
        if m := _DESCRITOR_LARGURA.match(token):
            largura = int(m.group(1)) or None
        elif m := _DESCRITOR_ALTURA.match(token):
            altura = int(m.group(1)) or None
        elif m := _DESCRITOR_DENSIDADE.match(token):
            densidade = float(m.group(1)) or None
    return CandidatoSrcset(
        url=url,
        largura=largura,
        altura=altura,
        densidade=densidade,
        descritor=descritor or None,
    )
