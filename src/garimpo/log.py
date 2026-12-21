"""Configuração de logging compartilhada."""

from __future__ import annotations

import logging

LOGGER_RAIZ = "garimpo"
_FORMATO = "%(asctime)s %(levelname)-7s %(name)s | %(message)s"


def configurar_logs(nivel: int | str = logging.INFO, *, usar_rich: bool = False) -> None:
    """Configura o logger ``garimpo`` uma única vez (idempotente).

    Na CLI os logs vão pro stderr via Rich, para não misturar com a saída estruturada
    (ex.: ``garimpo scan --json > itens.json`` continua gerando JSON limpo).
    """
    logger = logging.getLogger(LOGGER_RAIZ)
    logger.setLevel(nivel)
    for antigo in list(logger.handlers):
        logger.removeHandler(antigo)

    handler: logging.Handler
    if usar_rich:
        from rich.console import Console
        from rich.logging import RichHandler

        handler = RichHandler(
            console=Console(stderr=True),
            show_path=False,
            rich_tracebacks=True,
            markup=False,
        )
        handler.setFormatter(logging.Formatter("%(message)s", datefmt="%H:%M:%S"))
    else:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_FORMATO, datefmt="%Y-%m-%dT%H:%M:%S"))

    logger.addHandler(handler)
    logger.propagate = False

    # httpx loga cada request em INFO; só interessa em DEBUG.
    logging.getLogger("httpx").setLevel(
        logging.DEBUG if logger.level <= logging.DEBUG else logging.WARNING
    )
