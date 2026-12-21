"""Download assíncrono e concorrente dos arquivos escolhidos.

* Concorrência limitada por semáforo (``Config.concorrencia``);
* retry, timeout, SSRF e limite de bytes vêm do :class:`ClienteSeguro`;
* validação com Pillow roda em thread para não travar o event loop;
* os resultados são entregues **à medida que terminam** (``as_completed``), então quem
  consome (o empacotador) grava no zip sem esperar o lote inteiro e a memória fica
  limitada a ~``concorrencia × max_bytes_imagem``;
* vídeo, áudio, documento e arquivo vão direto para uma pasta temporária, sem passar pela memória.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from garimpo.config import Config
from garimpo.erros import BloqueadoPorRobots, GarimpoErro
from garimpo.formatos import Categoria, categoria_de
from garimpo.modelos import Alvo, Baixado, InfoArquivo, Status
from garimpo.nucleo.hls import baixar_hls
from garimpo.nucleo.qualidade import Filtro
from garimpo.nucleo.urls import formato_por_url
from garimpo.nucleo.validacao import identificar_arquivo, validar_content_type, validar_imagem
from garimpo.rede.cliente import ClienteSeguro
from garimpo.rede.robots import VerificadorRobots

logger = logging.getLogger(__name__)

HEADERS_IMAGEM = {"Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"}


class Downloader:
    def __init__(
        self,
        cliente: ClienteSeguro,
        config: Config,
        robots: VerificadorRobots | None = None,
        *,
        pasta_temporaria: Path,
        referer: str | None = None,
    ) -> None:
        self._cliente = cliente
        self._config = config
        self._robots = robots
        self._semaforo = asyncio.Semaphore(config.concorrencia)
        # abrir imagem gasta CPU e memória: poucas por vez, mesmo com muitos downloads
        self._validacoes = asyncio.Semaphore(max(1, config.concorrencia // 4))
        self._pasta = pasta_temporaria
        self._referer = {"Referer": referer} if referer else {}

    async def baixar(
        self, alvos: Sequence[Alvo], filtro: Filtro | None = None
    ) -> AsyncIterator[Baixado]:
        """Baixa todos os alvos e devolve cada resultado assim que fica pronto."""
        filtro = filtro or Filtro()
        tarefas = [
            asyncio.create_task(self._baixar_um(indice, alvo, filtro), name=f"garimpo-{indice}")
            for indice, alvo in enumerate(alvos, start=1)
        ]
        try:
            for proxima in asyncio.as_completed(tarefas):
                yield await proxima
        finally:
            for tarefa in tarefas:
                tarefa.cancel()
            await asyncio.gather(*tarefas, return_exceptions=True)

    async def _baixar_um(self, indice: int, alvo: Alvo, filtro: Filtro) -> Baixado:
        async with self._semaforo:
            try:
                return await self._processar(indice, alvo, filtro)
            except BloqueadoPorRobots as exc:
                logger.info("robots.txt bloqueou %s", alvo.url)
                return _falha(indice, alvo, Status.BLOQUEADA_ROBOTS, str(exc))
            except GarimpoErro as exc:
                logger.warning("falha url=%s erro=%s", alvo.url, exc)
                return _falha(indice, alvo, Status.ERRO, f"{type(exc).__name__}: {exc}")
            except Exception as exc:
                logger.exception("erro inesperado url=%s", alvo.url)
                return _falha(
                    indice, alvo, Status.ERRO, f"erro inesperado: {type(exc).__name__}: {exc}"
                )

    async def _processar(self, indice: int, alvo: Alvo, filtro: Filtro) -> Baixado:
        await self._cliente.guarda.validar(alvo.url)
        if not await self._permitido(alvo.url):
            raise BloqueadoPorRobots("robots.txt não permite")
        formato = alvo.formato or formato_por_url(alvo.url)
        if formato is not None and categoria_de(formato) is not Categoria.IMAGEM:
            return await self._processar_midia(indice, alvo, formato)
        return await self._processar_imagem(indice, alvo, filtro)

    async def _permitido(self, url: str) -> bool:
        return self._robots is None or await self._robots.permitido(url)

    async def _processar_midia(self, indice: int, alvo: Alvo, formato: str) -> Baixado:
        caminho = self._pasta / f"{indice}.parte"
        content_type: str | None = None
        if formato == "m3u8":
            info = InfoArquivo(
                await baixar_hls(
                    alvo.url, caminho, self._cliente, self._config, self._permitido, self._referer
                )
            )
        else:
            with caminho.open("wb") as arquivo:
                gravado = await self._cliente.gravar(
                    alvo.url,
                    arquivo,
                    max_bytes=self._config.max_bytes_midia,
                    headers=self._referer,
                )
            if gravado.status != 200:
                return _falha(indice, alvo, Status.ERRO, f"HTTP {gravado.status}")
            content_type = gravado.content_type
            info = await asyncio.to_thread(_identificar, caminho, formato)
        return Baixado(
            indice=indice,
            alvo=alvo,
            status=Status.OK,
            concluido_em=_agora(),
            caminho=caminho,
            info=info,
            content_type=content_type,
            sha256=await asyncio.to_thread(_sha256, caminho),
        )

    async def _processar_imagem(self, indice: int, alvo: Alvo, filtro: Filtro) -> Baixado:
        resposta = await self._cliente.ler(
            alvo.url,
            max_bytes=self._config.max_bytes_imagem,
            headers=HEADERS_IMAGEM | self._referer,
        )
        if resposta.status != 200:
            return _falha(indice, alvo, Status.ERRO, f"HTTP {resposta.status}")

        validar_content_type(resposta.content_type)
        async with self._validacoes:
            info = await asyncio.to_thread(validar_imagem, resposta.conteudo)

        if not filtro.aceita_medidas(info.largura, info.altura, info.formato):
            motivo = filtro.motivo_reprovacao(info.largura, info.altura, info.formato)
            return Baixado(
                indice=indice,
                alvo=alvo,
                status=Status.FILTRADA,
                concluido_em=_agora(),
                info=info,
                content_type=resposta.content_type,
                erro=motivo,
            )

        logger.debug(
            "ok url=%s bytes=%d formato=%s", alvo.url, len(resposta.conteudo), info.formato
        )
        return Baixado(
            indice=indice,
            alvo=alvo,
            status=Status.OK,
            concluido_em=_agora(),
            conteudo=resposta.conteudo,
            info=info,
            content_type=resposta.content_type,
            sha256=hashlib.sha256(resposta.conteudo).hexdigest(),
        )


def _identificar(caminho: Path, esperado: str) -> InfoArquivo:
    with caminho.open("rb") as arquivo:
        return identificar_arquivo(arquivo.read(4096), esperado)


def _sha256(caminho: Path) -> str:
    with caminho.open("rb") as arquivo:
        return hashlib.file_digest(arquivo, "sha256").hexdigest()


def _falha(indice: int, alvo: Alvo, status: Status, erro: str) -> Baixado:
    return Baixado(indice=indice, alvo=alvo, status=status, concluido_em=_agora(), erro=erro)


def _agora() -> datetime:
    return datetime.now(UTC)
