"""Nomes de arquivo seguros em qualquer sistema (inclusive Windows)."""

from __future__ import annotations

import re
import unicodedata

from garimpo.nucleo.urls import nome_base

RESERVADOS_WINDOWS = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_INVALIDOS = re.compile(r"[^A-Za-z0-9._-]+")
_REPETIDOS = re.compile(r"([-_.])[-_.]+")
TAMANHO_MAXIMO_RADICAL = 60


def sanitizar(texto: str, tamanho_maximo: int = TAMANHO_MAXIMO_RADICAL) -> str:
    """ASCII, sem separadores de caminho, sem nomes reservados e com tamanho limitado."""
    ascii_ = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    limpo = _INVALIDOS.sub("-", ascii_)
    limpo = _REPETIDOS.sub(r"\1", limpo).strip("-._")
    limpo = limpo[:tamanho_maximo].rstrip("-._")
    if not limpo:
        return "arquivo"
    if limpo.split(".", 1)[0].upper() in RESERVADOS_WINDOWS:
        limpo = f"_{limpo}"
    return limpo


def nome_arquivo(indice: int, url: str, formato: str, *, digitos: int = 3) -> str:
    """``007_foto-de-capa.jpg``: índice garante unicidade e preserva a ordem da página."""
    return f"{indice:0{digitos}d}_{sanitizar(nome_base(url))}.{formato}"
