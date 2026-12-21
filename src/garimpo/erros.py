"""Hierarquia de exceções do domínio.

Toda falha esperada vira uma subclasse de :class:`GarimpoErro`, assim as interfaces
(API e CLI) conseguem traduzir cada caso numa resposta clara sem ``except Exception``.
"""


class GarimpoErro(Exception):
    """Base de todos os erros esperados do Garimpo."""


class UrlInvalida(GarimpoErro):
    """URL malformada, com esquema não suportado ou cujo host não resolve."""


class UrlBloqueada(GarimpoErro):
    """URL aponta para rede privada, loopback ou outro destino proibido (proteção SSRF)."""


class BloqueadoPorRobots(GarimpoErro):
    """O robots.txt do site não permite que o Garimpo acesse essa URL."""


class TamanhoExcedido(GarimpoErro):
    """A resposta passou do limite de bytes configurado."""


class RespostaInvalida(GarimpoErro):
    """Status HTTP ou content-type inesperado."""


class ArquivoInvalido(GarimpoErro):
    """O conteúdo baixado não é o arquivo que deveria ser."""


class ErroDeRede(GarimpoErro):
    """Falha de transporte (timeout, conexão recusada etc.) depois de esgotar as tentativas."""


class RedirecionamentosDemais(ErroDeRede):
    """A cadeia de redirecionamentos passou do limite."""


class DominioNaoPermitido(GarimpoErro):
    """Este servidor público só varre uma lista fechada de domínios."""


class LimiteExcedido(GarimpoErro):
    """Muitas requisições do mesmo IP (ou servidor ocupado). Tente de novo em instantes."""

    def __init__(self, mensagem: str, espera_s: int = 60) -> None:
        super().__init__(mensagem)
        self.espera_s = espera_s
