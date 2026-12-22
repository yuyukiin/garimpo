"""Cliente HTTP assíncrono com SSRF, redirecionamento manual, retry e limite de bytes."""

from __future__ import annotations

import asyncio
import logging
import random
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import BinaryIO, TypeVar
from urllib.parse import urljoin

import httpx

from garimpo.config import Config
from garimpo.erros import ErroDeRede, RedirecionamentosDemais, TamanhoExcedido
from garimpo.rede.conexao import transporte_vigiado
from garimpo.rede.seguranca import GuardaRede

logger = logging.getLogger(__name__)

STATUS_REDIRECIONAMENTO = frozenset({301, 302, 303, 307, 308})
STATUS_RETENTAVEIS = frozenset({408, 425, 429, 500, 502, 503, 504})
_ESPERA_MAXIMA_S = 10.0
_BLOCO = 256 * 1024

T = TypeVar("T")


@dataclass(slots=True, frozen=True)
class Resposta:
    """Resposta já lida para a memória (com limite de tamanho)."""

    url: str
    status: int
    headers: httpx.Headers
    conteudo: bytes

    @property
    def content_type(self) -> str:
        bruto: str = self.headers.get("content-type", "")
        return bruto.split(";", 1)[0].strip().lower()

    @property
    def charset(self) -> str | None:
        bruto: str = self.headers.get("content-type", "")
        for parte in bruto.split(";")[1:]:
            chave, _, valor = parte.partition("=")
            if chave.strip().lower() == "charset" and valor.strip():
                return valor.strip().strip("\"'")
        return None


@dataclass(slots=True, frozen=True)
class Gravado:
    """Resposta cujo corpo foi para um arquivo (só quando o status é de sucesso)."""

    url: str
    status: int
    content_type: str
    intervalo: str | None = None


class ClienteSeguro:
    """Wrapper de ``httpx.AsyncClient`` que nunca segue redirect sem revalidar o destino."""

    def __init__(self, config: Config) -> None:
        self._config = config
        self.guarda = GuardaRede(
            permitir_rede_local=config.permitir_rede_local,
            so_portas_web=config.publico,
            resolver=config.resolver,
        )
        usa_proxy = config.usar_proxy_do_ambiente and _ha_proxy_no_ambiente()
        # Com proxy, o "IP conectado" é o do proxy, então a checagem pós-conexão não faz sentido.
        self._checar_ip_conectado = not usa_proxy
        limites = httpx.Limits(
            max_connections=config.concorrencia * 2, max_keepalive_connections=config.concorrencia
        )
        transporte = config.transport
        if transporte is None and not usa_proxy:
            transporte = transporte_vigiado(self.guarda, limites)
        self._http = httpx.AsyncClient(
            transport=transporte,
            timeout=httpx.Timeout(config.timeout, connect=min(config.timeout, 10.0)),
            headers={"User-Agent": config.user_agent, "Accept": "*/*"},
            follow_redirects=False,
            trust_env=config.usar_proxy_do_ambiente,
            limits=limites,
        )

    async def __aenter__(self) -> ClienteSeguro:
        return self

    async def __aexit__(
        self,
        tipo: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.fechar()

    async def fechar(self) -> None:
        await self._http.aclose()

    @asynccontextmanager
    async def abrir(
        self, url: str, *, headers: Mapping[str, str] | None = None
    ) -> AsyncIterator[httpx.Response]:
        """Abre a URL em modo streaming, validando cada salto de redirecionamento."""
        atual = url
        for _ in range(self._config.max_redirecionamentos + 1):
            await self.guarda.validar(atual)
            requisicao = self._http.build_request("GET", atual, headers=headers)
            resposta = await self._http.send(requisicao, stream=True)
            try:
                if self._checar_ip_conectado:
                    self.guarda.verificar_ip_conectado(_ip_do_servidor(resposta), atual)
                destino = resposta.headers.get("location")
                if resposta.status_code in STATUS_REDIRECIONAMENTO and destino:
                    atual = urljoin(str(resposta.url), destino.strip())
                    logger.debug("redirecionando para %s", atual)
                    continue
                yield resposta
                return
            finally:
                await resposta.aclose()
        raise RedirecionamentosDemais(
            f"mais de {self._config.max_redirecionamentos} redirecionamentos"
        )

    async def ler(
        self,
        url: str,
        *,
        max_bytes: int,
        headers: Mapping[str, str] | None = None,
        truncar: bool = False,
    ) -> Resposta:
        """Baixa a URL inteira para a memória, com retry e limite de tamanho.

        Com ``truncar=True`` (usado na sondagem de dimensões) a leitura para ao atingir
        ``max_bytes`` em vez de falhar.
        """

        async def consumir(resposta: httpx.Response) -> Resposta:
            conteudo = await _ler_corpo(resposta, max_bytes, truncar=truncar)
            return Resposta(str(resposta.url), resposta.status_code, resposta.headers, conteudo)

        return await self._com_retry(url, headers, consumir)

    async def gravar(
        self,
        url: str,
        arquivo: BinaryIO,
        *,
        max_bytes: int,
        headers: Mapping[str, str] | None = None,
    ) -> Gravado:
        """Baixa a URL para um arquivo aberto, a partir da posição atual, sem usar memória."""
        inicio = arquivo.tell()

        async def consumir(resposta: httpx.Response) -> Gravado:
            arquivo.seek(inicio)
            arquivo.truncate()
            if resposta.status_code in (200, 206):
                await _gravar_corpo(resposta, arquivo, max_bytes)
            content_type = resposta.headers.get("content-type", "").split(";", 1)[0]
            return Gravado(
                str(resposta.url),
                resposta.status_code,
                content_type.strip().lower(),
                resposta.headers.get("content-range"),
            )

        return await self._com_retry(url, headers, consumir)

    async def _com_retry(
        self,
        url: str,
        headers: Mapping[str, str] | None,
        consumir: Callable[[httpx.Response], Awaitable[T]],
    ) -> T:
        tentativas = self._config.tentativas
        for tentativa in range(1, tentativas + 1):
            try:
                async with self.abrir(url, headers=headers) as resposta:
                    ultima = tentativa == tentativas
                    if resposta.status_code in STATUS_RETENTAVEIS and not ultima:
                        espera = self._espera(tentativa, resposta.headers.get("retry-after"))
                        logger.info(
                            "HTTP %s em %s, nova tentativa %d/%d em %.1fs",
                            resposta.status_code,
                            url,
                            tentativa + 1,
                            tentativas,
                            espera,
                        )
                        await asyncio.sleep(espera)
                        continue
                    return await consumir(resposta)
            except httpx.TransportError as exc:
                descricao = f"{type(exc).__name__}: {exc}".rstrip(": ")
                if tentativa == tentativas:
                    raise ErroDeRede(descricao) from exc
                espera = self._espera(tentativa, None)
                logger.info(
                    "%s em %s, nova tentativa %d/%d em %.1fs",
                    descricao,
                    url,
                    tentativa + 1,
                    tentativas,
                    espera,
                )
                await asyncio.sleep(espera)
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                # erros não transitórios (gzip corrompido, URL que o httpx rejeita...)
                raise ErroDeRede(f"{type(exc).__name__}: {exc}") from exc
        raise AssertionError("inalcançável")  # pragma: no cover

    def _espera(self, tentativa: int, retry_after: str | None) -> float:
        if retry_after:
            segundos = _interpretar_retry_after(retry_after)
            if segundos is not None:
                return min(segundos, _ESPERA_MAXIMA_S)
        base = self._config.backoff_base
        espera = base * 2.0 ** (tentativa - 1) + random.uniform(0, base)
        return min(espera, _ESPERA_MAXIMA_S)


def _conferir_tamanho_declarado(resposta: httpx.Response, max_bytes: int) -> None:
    declarado = resposta.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > max_bytes:
        raise TamanhoExcedido(f"content-length {int(declarado)} > limite {max_bytes} bytes")


async def _gravar_corpo(resposta: httpx.Response, arquivo: BinaryIO, max_bytes: int) -> None:
    _conferir_tamanho_declarado(resposta, max_bytes)
    total = 0
    async for pedaco in resposta.aiter_bytes(_BLOCO):
        total += len(pedaco)
        if total > max_bytes:
            raise TamanhoExcedido(f"resposta passou de {max_bytes} bytes")
        await asyncio.to_thread(arquivo.write, pedaco)


async def _ler_corpo(resposta: httpx.Response, max_bytes: int, *, truncar: bool) -> bytes:
    if not truncar:
        _conferir_tamanho_declarado(resposta, max_bytes)
    buffer = bytearray()
    async for pedaco in resposta.aiter_bytes():
        buffer.extend(pedaco)
        if len(buffer) > max_bytes:
            if truncar:
                return bytes(buffer[:max_bytes])
            raise TamanhoExcedido(f"resposta passou de {max_bytes} bytes")
    return bytes(buffer)


def _interpretar_retry_after(valor: str) -> float | None:
    valor = valor.strip()
    if valor.isdigit():
        return float(valor)
    try:
        quando = parsedate_to_datetime(valor)
    except (TypeError, ValueError):
        return None
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=UTC)
    return max(0.0, (quando - datetime.now(UTC)).total_seconds())


def _ip_do_servidor(resposta: httpx.Response) -> str | None:
    stream = resposta.extensions.get("network_stream")
    if stream is None:
        return None
    try:
        endereco = stream.get_extra_info("server_addr")
    except Exception:
        return None
    if isinstance(endereco, tuple) and endereco:
        return str(endereco[0])
    return None


def _ha_proxy_no_ambiente() -> bool:
    proxies = urllib.request.getproxies()
    return any(chave in proxies for chave in ("http", "https", "all"))
