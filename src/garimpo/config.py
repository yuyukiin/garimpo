"""Configuração imutável compartilhada pelo núcleo e pelas interfaces."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, fields, replace
from typing import Any

import httpx

from garimpo import __version__

Resolver = Callable[[str], Awaitable[list[str]]]
"""Função assíncrona que resolve um hostname para uma lista de IPs (injetável em testes)."""

USER_AGENT_PADRAO = f"Garimpo/{__version__} (+https://github.com/yuyukiin/garimpo)"
TOKEN_ROBOTS = "Garimpo"

_MB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class Config:
    """Parâmetros de rede, limites e políticas.

    ``transport`` e ``resolver`` existem para injeção de dependência nos testes
    (``httpx.MockTransport`` e um DNS falso), então nenhum teste precisa de internet.
    """

    user_agent: str = USER_AGENT_PADRAO
    timeout: float = 15.0
    tentativas: int = 3
    backoff_base: float = 0.5
    concorrencia: int = 8
    max_redirecionamentos: int = 5
    max_bytes_imagem: int = 25 * _MB
    max_bytes_midia: int = 1024 * _MB
    """Limite de cada vídeo, áudio, documento ou arquivo (gravados em disco, não na memória)."""
    max_bytes_pagina: int = 5 * _MB
    max_bytes_total: int = 4096 * _MB
    max_itens: int = 1000
    bytes_sondagem: int = 64 * 1024
    respeitar_robots: bool = True
    permitir_rede_local: bool = False
    usar_proxy_do_ambiente: bool = True
    publico: bool = False
    """Modo servidor público: robots.txt obrigatório, rede local proibida e limite por IP."""
    dominios_permitidos: str = ""
    """Lista separada por vírgula. Vazia = qualquer site. Só vale no modo público."""
    token: str = field(default="", repr=False)
    """Quem manda ``X-Garimpo-Token`` igual a este valor passa pelas restrições do modo público."""
    cabecalho_ip: str = ""
    """Cabeçalho com o IP real do cliente, posto pelo proxy (Render: ``True-Client-IP``).
    Vazio = usa o IP da conexão. Nunca aponte para ``X-Forwarded-For``: o cliente forja."""
    limite_por_minuto: int = 20
    max_downloads_simultaneos: int = 3
    max_varreduras_simultaneas: int = 6
    max_bytes_por_dia: int = 0
    """Quanto o modo público entrega por dia, somando todo mundo. Zero = sem limite."""
    origens_permitidas: str = ""
    """Sites que podem chamar a API pelo navegador (CORS), separados por vírgula."""
    transport: httpx.AsyncBaseTransport | None = field(default=None, compare=False, repr=False)
    resolver: Resolver | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.concorrencia < 1:
            raise ValueError("concorrencia precisa ser >= 1")
        if self.tentativas < 1:
            raise ValueError("tentativas precisa ser >= 1")
        if self.timeout <= 0:
            raise ValueError("timeout precisa ser > 0")
        if self.limite_por_minuto < 1:
            raise ValueError("limite_por_minuto precisa ser >= 1")
        if self.max_downloads_simultaneos < 1:
            raise ValueError("max_downloads_simultaneos precisa ser >= 1")

    @property
    def dominios(self) -> tuple[str, ...]:
        """``dominios_permitidos`` normalizado (minúsculas, sem vazios)."""
        partes = (d.strip().lower().lstrip(".") for d in self.dominios_permitidos.split(","))
        return tuple(d for d in partes if d)

    @property
    def origens(self) -> tuple[str, ...]:
        partes = (o.strip().rstrip("/") for o in self.origens_permitidas.split(","))
        return tuple(o for o in partes if o)

    def com(self, **mudancas: Any) -> Config:
        """Cópia com campos alterados (atalho para ``dataclasses.replace``)."""
        return replace(self, **mudancas)

    @classmethod
    def do_ambiente(cls, prefixo: str = "GARIMPO_") -> Config:
        """Lê overrides de variáveis de ambiente, ex.: ``GARIMPO_CONCORRENCIA=16``.

        Só campos simples (str, int, float, bool) podem ser configurados assim.
        """
        conversores: dict[str, Callable[[str], Any]] = {
            "str": str,
            "int": int,
            "float": float,
            "bool": _para_bool,
        }
        valores: dict[str, Any] = {}
        for campo in fields(cls):
            bruto = os.environ.get(f"{prefixo}{campo.name.upper()}")
            tipo = (
                campo.type if isinstance(campo.type, str) else getattr(campo.type, "__name__", "")
            )
            if bruto is None or tipo not in conversores:
                continue
            try:
                valores[campo.name] = conversores[tipo](bruto)
            except ValueError as exc:
                raise ValueError(
                    f"valor inválido para {prefixo}{campo.name.upper()}: {bruto!r}"
                ) from exc
        return cls(**valores)


def _para_bool(valor: str) -> bool:
    normalizado = valor.strip().lower()
    if normalizado in {"1", "true", "sim", "s", "yes", "y", "on"}:
        return True
    if normalizado in {"0", "false", "nao", "não", "n", "no", "off", ""}:
        return False
    raise ValueError(valor)
