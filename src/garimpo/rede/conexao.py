"""Conexão presa ao IP que foi validado.

Validar o DNS e deixar o ``httpx`` resolver de novo abre uma brecha: o servidor de DNS do atacante
responde um IP público na checagem e ``10.0.0.1`` na conexão (DNS rebinding). Aqui a conexão usa só
os endereços já aprovados pela :class:`GuardaRede`. O TLS continua conferindo o nome do host.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import httpcore
import httpx

from garimpo.rede.seguranca import GuardaRede


class RedeVigiada(httpcore.AnyIOBackend):
    def __init__(self, guarda: GuardaRede) -> None:
        self._guarda = guarda

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        falha: Exception = httpcore.ConnectError(f"sem endereço para {host}")
        for ip in await self._guarda.enderecos(host):
            try:
                return await super().connect_tcp(ip, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                falha = exc
        raise falha


def transporte_vigiado(guarda: GuardaRede, limites: httpx.Limits) -> httpx.AsyncHTTPTransport:
    transporte = httpx.AsyncHTTPTransport(limits=limites, trust_env=False)
    # O httpx não expõe essa opção do httpcore. Um teste acusa se o atributo mudar de nome.
    transporte._pool._network_backend = RedeVigiada(guarda)
    return transporte
