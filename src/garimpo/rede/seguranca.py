"""Proteção contra SSRF.

O Garimpo baixa URLs que vêm de fora (o link colado e tudo que está no HTML dele).
Sem esse filtro, uma página maliciosa poderia apontar ``<img src="http://169.254.169.254/...">``
e fazer o servidor buscar metadados da nuvem ou serviços internos.

Estratégia em camadas:

1. **Antes de conectar**: esquema precisa ser http/https e *todos* os IPs que o host
   resolve precisam ser públicos (``ipaddress.is_global``).
2. **A cada redirecionamento**: o destino é validado de novo (ver ``ClienteSeguro``).
3. **Ao conectar**: a conexão só usa os IPs aprovados na etapa 1 (ver ``RedeVigiada``), e o IP
   real do socket ainda é conferido depois. É a defesa contra DNS rebinding.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from urllib.parse import urlsplit

from garimpo.config import Resolver
from garimpo.erros import UrlBloqueada, UrlInvalida

logger = logging.getLogger(__name__)

ESQUEMAS_PERMITIDOS = frozenset({"http", "https"})
PORTAS_WEB = frozenset({None, 80, 443})
_HOSTS_LOCAIS = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})


def ip_eh_publico(ip: str) -> bool:
    """``True`` se o IP é roteável na internet pública.

    Desembrulha IPv4 dentro de IPv6 (``::ffff:127.0.0.1``, 6to4, Teredo) para não deixar
    um endereço privado passar disfarçado.
    """
    try:
        endereco = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False

    if isinstance(endereco, ipaddress.IPv6Address):
        embutido = endereco.ipv4_mapped or endereco.sixtofour
        if embutido is None and endereco.teredo is not None:
            embutido = endereco.teredo[1]
        if embutido is not None:
            return ip_eh_publico(str(embutido))

    return endereco.is_global and not endereco.is_multicast


async def resolver_dns(host: str) -> list[str]:
    """Resolve o host usando o resolvedor do sistema sem bloquear o event loop."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UrlInvalida(f"não foi possível resolver o host {host!r}") from exc
    return sorted({str(info[4][0]) for info in infos})


class GuardaRede:
    """Valida se uma URL pode ser acessada."""

    def __init__(
        self,
        *,
        permitir_rede_local: bool = False,
        so_portas_web: bool = False,
        resolver: Resolver | None = None,
    ) -> None:
        self._so_portas_web = so_portas_web
        self._permitir_rede_local = permitir_rede_local
        self._resolver: Resolver = resolver or resolver_dns
        self._cache: dict[str, list[str]] = {}

    @property
    def permitir_rede_local(self) -> bool:
        return self._permitir_rede_local

    async def validar(self, url: str) -> None:
        """Levanta :class:`UrlInvalida` ou :class:`UrlBloqueada` se a URL não puder ser acessada."""
        partes = urlsplit(url)
        if partes.scheme.lower() not in ESQUEMAS_PERMITIDOS:
            raise UrlInvalida(f"esquema não suportado: {partes.scheme or '(vazio)'!r}")
        host = (partes.hostname or "").rstrip(".").lower()
        if not host:
            raise UrlInvalida(f"URL sem host: {url!r}")
        try:
            porta = partes.port  # porta inválida levanta ValueError
        except ValueError as exc:
            raise UrlInvalida(f"porta inválida em {url!r}") from exc

        if self._so_portas_web and porta not in PORTAS_WEB:
            raise UrlBloqueada(f"porta não permitida: {porta}")
        await self.enderecos(host)

    async def enderecos(self, host: str) -> list[str]:
        """IPs em que é permitido conectar, com IPv4 primeiro (nem todo servidor tem IPv6)."""
        if self._permitir_rede_local:
            return [host]
        if host in _HOSTS_LOCAIS or host.endswith(".localhost"):
            raise UrlBloqueada(f"host local bloqueado: {host}")

        ips = await self._resolver_com_cache(host)
        for ip in ips:
            if not ip_eh_publico(ip):
                logger.warning("SSRF bloqueado host=%s ip=%s", host, ip)
                raise UrlBloqueada(f"{host} aponta para endereço não público ({ip})")
        return sorted(ips, key=lambda ip: ":" in ip)

    def verificar_ip_conectado(self, ip: str | None, url: str) -> None:
        """Confere o IP do socket já conectado (defesa contra DNS rebinding)."""
        if self._permitir_rede_local or ip is None:
            return
        if not ip_eh_publico(ip):
            logger.warning("SSRF bloqueado após conexão url=%s ip=%s", url, ip)
            raise UrlBloqueada(f"conexão terminou em endereço não público ({ip})")

    async def _resolver_com_cache(self, host: str) -> list[str]:
        try:
            return [str(ipaddress.ip_address(host.strip("[]")))]
        except ValueError:
            pass
        if host not in self._cache:
            ips = await self._resolver(host)
            if not ips:
                raise UrlInvalida(f"o host {host!r} não resolveu para nenhum IP")
            self._cache[host] = ips
        return self._cache[host]
