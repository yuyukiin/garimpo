"""Limitador por IP: janela deslizante com relógio injetado."""

from __future__ import annotations

import pytest

from garimpo.erros import LimiteExcedido
from garimpo.interfaces.limite import LimitePorIp


class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora


def test_bloqueia_depois_do_maximo_e_libera_com_o_tempo() -> None:
    relogio = Relogio()
    limite = LimitePorIp(2, 60, relogio)
    limite.registrar("1.1.1.1")
    relogio.agora += 10
    limite.registrar("1.1.1.1")
    with pytest.raises(LimiteExcedido) as erro:
        limite.registrar("1.1.1.1")
    assert erro.value.espera_s == 50  # o primeiro acesso sai da janela em 50s
    relogio.agora += 51
    limite.registrar("1.1.1.1")


def test_ips_diferentes_nao_se_afetam() -> None:
    limite = LimitePorIp(1, 60, Relogio())
    limite.registrar("1.1.1.1")
    limite.registrar("2.2.2.2")
    with pytest.raises(LimiteExcedido):
        limite.registrar("1.1.1.1")


def test_memoria_nao_cresce_sem_limite(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("garimpo.interfaces.limite.MAX_IPS_RASTREADOS", 5)
    relogio = Relogio()
    limite = LimitePorIp(1, 60, relogio)
    for i in range(5):
        limite.registrar(f"10.0.0.{i}")
    relogio.agora += 120  # todos ficaram inativos
    limite.registrar("10.0.1.1")
    assert len(limite._acessos) == 1
