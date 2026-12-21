"""Limites do modo público: pedidos por IP e bytes entregues por dia.

Ficam em memória. É um processo só, então não precisa de Redis.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, date, datetime

from garimpo.erros import LimiteExcedido

MAX_IPS_RASTREADOS = 10_000


class LimitePorIp:
    def __init__(
        self,
        maximo: int,
        janela_s: float = 60.0,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._maximo = maximo
        self._janela_s = janela_s
        self._relogio = relogio
        self._acessos: dict[str, deque[float]] = {}

    def registrar(self, ip: str) -> None:
        """Conta um acesso de ``ip``; levanta :class:`LimiteExcedido` se passou do máximo."""
        agora = self._relogio()
        corte = agora - self._janela_s
        fila = self._acessos.setdefault(ip, deque())
        while fila and fila[0] <= corte:
            fila.popleft()
        if len(fila) >= self._maximo:
            espera = max(1, math.ceil(fila[0] + self._janela_s - agora))
            raise LimiteExcedido(
                f"muitas requisições deste IP (máximo {self._maximo} por minuto). "
                f"Tente de novo em {espera}s.",
                espera_s=espera,
            )
        fila.append(agora)
        if len(self._acessos) > MAX_IPS_RASTREADOS:
            self._descartar_inativos(corte)

    def _descartar_inativos(self, corte: float) -> None:
        for ip in [i for i, f in self._acessos.items() if not f or f[-1] <= corte]:
            del self._acessos[ip]


class CotaDiaria:
    """Total de bytes entregues por dia (UTC). O plano gratuito do servidor tem franquia mensal:
    sem isto, uma pessoa só poderia derrubar o serviço pelo resto do mês."""

    def __init__(
        self, maximo: int, hoje: Callable[[], date] = lambda: datetime.now(UTC).date()
    ) -> None:
        self._maximo = maximo
        self._hoje = hoje
        self._dia = hoje()
        self._usados = 0

    def conferir(self) -> None:
        if self._hoje() != self._dia:
            self._dia, self._usados = self._hoje(), 0
        if self._maximo and self._usados >= self._maximo:
            raise LimiteExcedido(
                "o limite gratuito de downloads de hoje acabou. Volte amanhã.", 3600
            )

    def gastar(self, quantidade: int) -> None:
        self.conferir()
        self._usados += quantidade
