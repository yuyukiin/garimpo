"""Camada de rede: cliente HTTP com proteção SSRF, retry e limites; robots.txt."""

from garimpo.rede.cliente import ClienteSeguro, Resposta
from garimpo.rede.robots import VerificadorRobots
from garimpo.rede.seguranca import GuardaRede, ip_eh_publico

__all__ = ["ClienteSeguro", "GuardaRede", "Resposta", "VerificadorRobots", "ip_eh_publico"]
