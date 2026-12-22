"""API HTTP (FastAPI) + página web estática.

Rodar: ``garimpo web`` ou ``uvicorn garimpo.interfaces.api:criar_app --factory``.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import shutil
import tempfile
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from garimpo import __version__
from garimpo.config import Config
from garimpo.erros import (
    BloqueadoPorRobots,
    DominioNaoPermitido,
    ErroDeRede,
    GarimpoErro,
    LimiteExcedido,
    RespostaInvalida,
    TamanhoExcedido,
    UrlBloqueada,
    UrlInvalida,
)
from garimpo.formatos import Categoria
from garimpo.interfaces.jobs import GerenciadorDownloads, Job
from garimpo.interfaces.limite import CotaDiaria, LimitePorIp
from garimpo.modelos import Alvo, ResultadoVarredura
from garimpo.nucleo import servico, videos
from garimpo.nucleo.nomes import sanitizar
from garimpo.nucleo.qualidade import Filtro
from garimpo.nucleo.validacao import limitar_pixels

logger = logging.getLogger(__name__)

PASTA_WEB = Path(__file__).parent / "web"

CSP = (
    "default-src 'self'; "
    "img-src 'self' http: https: data: blob:; "
    "media-src 'self' http: https:; "
    "style-src 'self'; "
    "font-src 'self'; "
    "script-src 'self'; "
    "connect-src 'self' https://www.youtube.com https://vimeo.com; "
    "frame-src https://www.youtube-nocookie.com https://player.vimeo.com; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)

STATUS_POR_ERRO: dict[type[GarimpoErro], int] = {
    UrlInvalida: 400,
    UrlBloqueada: 400,
    BloqueadoPorRobots: 403,
    DominioNaoPermitido: 403,
    LimiteExcedido: 429,
    TamanhoExcedido: 413,
    RespostaInvalida: 422,
    ErroDeRede: 502,
}


# --------------------------------------------------------------------------- schemas

PIXELS_NO_MODO_PUBLICO = 40_000_000

UrlTexto = Annotated[str, Field(min_length=1, max_length=4096)]


class VarreduraEntrada(BaseModel):
    url: UrlTexto
    sondar: bool = False
    respeitar_robots: bool = True


class VideoEntrada(BaseModel):
    url: UrlTexto


class VideoDownload(VideoEntrada):
    resolucao: int = Field(ge=1, le=16384)


class VarianteSaida(BaseModel):
    url: str
    origem: str
    largura: int | None
    altura: int | None
    densidade: float | None
    descritor: str | None
    formato: str | None
    bytes: int | None


class ItemSaida(BaseModel):
    id: str
    categoria: Categoria
    alt: str | None
    previa: str | None
    origens: list[str]
    variantes: list[VarianteSaida]


class VarreduraSaida(BaseModel):
    pagina: str
    titulo: str | None
    varrido_em: datetime
    total_itens: int
    total_variantes: int
    avisos: list[str]
    itens: list[ItemSaida]

    @classmethod
    def de(cls, resultado: ResultadoVarredura) -> VarreduraSaida:
        return cls(
            pagina=resultado.pagina,
            titulo=resultado.titulo,
            varrido_em=resultado.varrido_em,
            total_itens=len(resultado.itens),
            total_variantes=resultado.total_variantes,
            avisos=resultado.avisos,
            itens=[
                ItemSaida(
                    id=item.id,
                    categoria=item.categoria,
                    alt=item.alt,
                    previa=item.previa,
                    origens=item.origens,
                    variantes=[VarianteSaida(**asdict(v)) for v in item.variantes],
                )
                for item in resultado.itens
            ],
        )


class AlvoEntrada(BaseModel):
    url: UrlTexto
    item_id: str | None = Field(default=None, max_length=64)
    origem: str | None = Field(default=None, max_length=32)
    alt: str | None = Field(default=None, max_length=1000)
    formato: str | None = Field(default=None, max_length=8)


class DownloadEntrada(BaseModel):
    pagina: UrlTexto
    arquivos: list[AlvoEntrada] = Field(min_length=1)
    min_largura: int = Field(default=0, ge=0, le=100_000)
    min_altura: int = Field(default=0, ge=0, le=100_000)
    tipos: list[str] | None = None
    categorias: list[Categoria] | None = None
    qualidade: str | None = Field(
        default=None, max_length=16, description="só informativo, vai pro manifest"
    )
    respeitar_robots: bool = True


# --------------------------------------------------------------------------- app


def criar_app(config: Config | None = None) -> FastAPI:
    config = config or Config.do_ambiente()
    jobs = GerenciadorDownloads()
    catalogo = videos.Catalogo()
    preparando = asyncio.Lock()

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        yield
        await jobs.encerrar()

    app = FastAPI(
        lifespan=ciclo_de_vida,
        title="Garimpo",
        version=__version__,
        description="Encontra as mídias de uma página e baixa as escolhidas num .zip com manifest.",
    )
    app.state.config = config
    app.state.jobs = jobs
    limite = LimitePorIp(config.limite_por_minuto)
    cota = CotaDiaria(config.max_bytes_por_dia if config.publico else 0)
    varreduras = asyncio.Semaphore(config.max_varreduras_simultaneas)
    if config.publico:
        limitar_pixels(PIXELS_NO_MODO_PUBLICO)
    if config.origens:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(config.origens),
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
        )

    @app.exception_handler(GarimpoErro)
    async def _tratar_erro(_: Request, exc: GarimpoErro) -> JSONResponse:
        status = next((s for tipo, s in STATUS_POR_ERRO.items() if isinstance(exc, tipo)), 400)
        logger.info("requisição recusada status=%d erro=%s: %s", status, type(exc).__name__, exc)
        cabecalhos = {"Retry-After": str(exc.espera_s)} if isinstance(exc, LimiteExcedido) else {}
        return JSONResponse(
            status_code=status,
            content={"erro": type(exc).__name__, "detail": str(exc)},
            headers=cabecalhos,
        )

    @app.exception_handler(ValueError)
    async def _tratar_valor(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"erro": "ValorInvalido", "detail": str(exc)})

    @app.get("/", include_in_schema=False)
    async def pagina_inicial() -> FileResponse:
        return FileResponse(
            PASTA_WEB / "index.html",
            headers={"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff"},
        )

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(PASTA_WEB / "marca" / "favicon.ico", media_type="image/x-icon")

    @app.get("/api/saude")
    async def saude() -> dict[str, Any]:
        return {"status": "ok", "versao": __version__, "publico": config.publico}

    @app.post("/api/videos")
    async def formatos_video(entrada: VideoEntrada, request: Request) -> dict[str, Any]:
        pagina = videos.canonica(entrada.url)
        cfg = _politica(request, limite, pagina, True)
        video = await catalogo.ler(pagina, cfg)
        return video.publico(min(cfg.max_bytes_midia, cfg.max_bytes_total))

    @app.post("/api/videos/baixar", response_class=FileResponse)
    async def baixar_video(entrada: VideoDownload, request: Request) -> FileResponse:
        pagina = videos.canonica(entrada.url)
        cfg = _politica(request, limite, pagina, True, ocupa_vaga=jobs)
        cota.conferir()
        if preparando.locked():
            raise LimiteExcedido("Há outro vídeo em preparação. Tente novamente em instantes.", 15)
        async with preparando:
            video = await catalogo.ler(pagina, cfg)
            versao = video.versoes.get(entrada.resolucao)
            if not versao:
                raise RespostaInvalida(
                    "Esta resolução não está disponível. Consulte o vídeo novamente."
                )
            pasta = Path(tempfile.mkdtemp(prefix="garimpo-video-"))
            try:
                try:
                    async with asyncio.timeout(180):
                        saida = await videos.preparar(versao, pasta, cfg)
                except TimeoutError as exc:
                    raise ErroDeRede("O download demorou demais. Tente uma versão menor.") from exc
                cota.gastar(saida.stat().st_size)
                return FileResponse(
                    saida,
                    media_type="video/mp4",
                    filename=f"{sanitizar(video.titulo)}-{versao.resolucao}p.mp4",
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
                    background=BackgroundTask(shutil.rmtree, pasta, ignore_errors=True),
                )
            except BaseException:
                shutil.rmtree(pasta, ignore_errors=True)
                raise

    @app.post("/api/varrer", response_model=VarreduraSaida)
    async def varrer(entrada: VarreduraEntrada, request: Request) -> VarreduraSaida:
        cfg = _politica(request, limite, entrada.url, entrada.respeitar_robots)
        if cfg.publico and varreduras.locked():
            raise LimiteExcedido("muita gente usando agora. Tente em alguns segundos.", 10)
        async with varreduras:
            resultado = await servico.varrer(entrada.url, cfg, sondar=entrada.sondar)
        return VarreduraSaida.de(resultado)

    @app.post("/api/baixar", response_class=FileResponse)
    async def baixar(entrada: DownloadEntrada, request: Request) -> FileResponse:
        cfg = _politica(request, limite, entrada.pagina, entrada.respeitar_robots, ocupa_vaga=jobs)
        cota.conferir()
        alvos, filtro, parametros = _preparar(entrada, cfg)
        caminho = Path(tempfile.gettempdir()) / f"garimpo-{uuid4().hex}.zip"
        try:
            resumo = await servico.baixar(
                alvos,
                caminho,
                cfg,
                pagina=entrada.pagina,
                filtro=filtro,
                parametros=parametros,
            )
        except BaseException:
            caminho.unlink(missing_ok=True)
            raise

        cota.gastar(caminho.stat().st_size)
        resumo_publico = {k: v for k, v in asdict(resumo).items() if k != "arquivo_saida"}
        return FileResponse(
            caminho,
            media_type="application/zip",
            filename=_nome_zip(entrada.pagina),
            headers={"X-Garimpo-Resumo": json.dumps(resumo_publico)},
            background=BackgroundTask(caminho.unlink, missing_ok=True),
        )

    @app.post("/api/downloads", status_code=202)
    async def criar_download(entrada: DownloadEntrada, request: Request) -> dict[str, Any]:
        """Inicia o download em segundo plano; acompanhe em ``GET /api/downloads/{id}``."""
        cfg = _politica(request, limite, entrada.pagina, entrada.respeitar_robots, ocupa_vaga=jobs)
        cota.conferir()
        alvos, filtro, parametros = _preparar(entrada, cfg)
        job = jobs.criar(alvos, cfg, pagina=entrada.pagina, filtro=filtro, parametros=parametros)
        return job.publico()

    @app.get("/api/downloads/{job_id}")
    async def status_download(job_id: str) -> dict[str, Any]:
        return _job(jobs, job_id).publico()

    @app.get("/api/downloads/{job_id}/zip", response_class=FileResponse)
    async def zip_download(job_id: str) -> FileResponse:
        job = _job_concluido(jobs, job_id)
        cota.gastar(job.caminho.stat().st_size)
        return FileResponse(
            job.caminho, media_type="application/zip", filename=_nome_zip(job.pagina)
        )

    @app.get("/api/downloads/{job_id}/manifest.{extensao}")
    async def manifest_download(job_id: str, extensao: Literal["json", "csv"]) -> Response:
        job = _job_concluido(jobs, job_id)
        with zipfile.ZipFile(job.caminho) as arquivo:
            conteudo = arquivo.read(f"manifest.{extensao}")
        tipo = "application/json" if extensao == "json" else "text/csv"
        return Response(
            conteudo,
            media_type=f"{tipo}; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="manifest.{extensao}"'},
        )

    app.mount("/static", StaticFiles(directory=PASTA_WEB), name="static")
    return app


def _politica(
    request: Request,
    limite: LimitePorIp,
    url: str,
    respeitar_robots: bool,
    *,
    ocupa_vaga: GerenciadorDownloads | None = None,
) -> Config:
    """Config efetiva da requisição, aplicando as regras do modo público.

    Fora do modo público só repassa ``respeitar_robots``. No modo público, quem não
    manda o token certo tem robots.txt obrigatório, rede local proibida, lista de
    domínios (se houver) e limite por IP.
    """
    config = _config(request.app)
    if not config.publico:
        return config.com(respeitar_robots=respeitar_robots)
    if _tem_token(request, config):
        return config.com(respeitar_robots=respeitar_robots)

    host = (urlsplit(url if "//" in url else f"//{url}").hostname or "").lower()
    if config.dominios and not any(host == d or host.endswith(f".{d}") for d in config.dominios):
        raise DominioNaoPermitido(
            f"este servidor só varre: {', '.join(config.dominios)}. "
            "Para qualquer site, instale o Garimpo e rode localmente."
        )
    limite.registrar(_ip_do_cliente(request, config))
    # os downloads ocupam memória e disco do servidor gratuito: limita quantos ao mesmo tempo
    if ocupa_vaga is not None and ocupa_vaga.ativos() >= config.max_downloads_simultaneos:
        raise LimiteExcedido("servidor ocupado com outros downloads. Tente em alguns segundos.", 15)
    return config.com(respeitar_robots=True, permitir_rede_local=False)


def _ip_do_cliente(request: Request, config: Config) -> str:
    """IP usado no limite. Atrás de proxy, só confia no cabeçalho que o operador escolheu."""
    if config.cabecalho_ip:
        valor = request.headers.get(config.cabecalho_ip, "").split(",")[0].strip()
        if valor:
            return valor
    return request.client.host if request.client else "desconhecido"


def _tem_token(request: Request, config: Config) -> bool:
    enviado = request.headers.get("x-garimpo-token", "")
    return bool(config.token) and hmac.compare_digest(enviado, config.token)


def _preparar(entrada: DownloadEntrada, cfg: Config) -> tuple[list[Alvo], Filtro, dict[str, Any]]:
    if len(entrada.arquivos) > cfg.max_itens:
        raise ValueError(f"no máximo {cfg.max_itens} arquivos por download")
    filtro = Filtro.criar(
        entrada.min_largura, entrada.min_altura, entrada.tipos, entrada.categorias
    )
    alvos = [
        Alvo(url=a.url, item_id=a.item_id, origem=a.origem, alt=a.alt, formato=a.formato)
        for a in entrada.arquivos
    ]
    parametros: dict[str, Any] = {
        "qualidade": entrada.qualidade,
        "min_largura": entrada.min_largura,
        "min_altura": entrada.min_altura,
        "tipos": sorted(filtro.tipos) if filtro.tipos else None,
        "categorias": sorted(filtro.categorias) if filtro.categorias else None,
        "respeitar_robots": cfg.respeitar_robots,
        "origem_requisicao": "web",
    }
    return alvos, filtro, parametros


def _job(jobs: GerenciadorDownloads, job_id: str) -> Job:
    job = jobs.obter(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="download não encontrado (pode ter expirado)")
    return job


def _job_concluido(jobs: GerenciadorDownloads, job_id: str) -> Job:
    job = _job(jobs, job_id)
    if job.estado != "concluido":
        raise HTTPException(
            status_code=409, detail=f"download ainda não terminou (estado: {job.estado})"
        )
    return job


def _config(app: FastAPI) -> Config:
    config: Config = app.state.config
    return config


def _nome_zip(pagina: str) -> str:
    host = sanitizar(urlsplit(pagina).hostname or "pagina", 40)
    carimbo = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return f"garimpo-{host}-{carimbo}.zip"
