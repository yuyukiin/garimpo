"""Vídeos públicos individuais. Só o servidor conhece os endereços temporários das faixas."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import parse_qs, urlsplit

from imageio_ffmpeg import get_ffmpeg_exe

from garimpo.config import Config
from garimpo.erros import (
    BloqueadoPorRobots,
    ErroDeRede,
    LimiteExcedido,
    RespostaInvalida,
    TamanhoExcedido,
    UrlInvalida,
)
from garimpo.rede.cliente import ClienteSeguro
from garimpo.rede.robots import VerificadorRobots

YOUTUBE = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}
CDNS = ("googlevideo.com", "vimeocdn.com", "vimeo.com", "akamaized.net")
BLOCO = 8 * 1024 * 1024


def canonica(url: str) -> str:
    """Descarta parâmetros de rastreio, playlists e URLs aninhadas antes de chamar o extrator."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or p.username is not None or p.port is not None:
        raise UrlInvalida("Use o link público de um vídeo.")
    host = p.hostname
    caminho = p.path.rstrip("/")
    codigo = ""
    if host in ("youtu.be", "www.youtu.be"):
        codigo = caminho.removeprefix("/")
    elif host in YOUTUBE:
        if caminho == "/watch":
            codigo = parse_qs(p.query).get("v", [""])[0]
        elif m := re.fullmatch(r"/(?:shorts|embed|live|v)/([\w-]{11})", caminho):
            codigo = m[1]
    elif host in ("vimeo.com", "www.vimeo.com", "player.vimeo.com") and (
        m := re.fullmatch(r"/(?:video/)?([0-9]{1,15})", caminho)
    ):
        return "https://vimeo.com/" + m[1]
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", codigo):
        return "https://www.youtube.com/watch?v=" + codigo
    raise UrlInvalida("Cole o link de um vídeo do YouTube ou Vimeo, sem canal ou lista.")


async def _executar(*args: str, prazo: int) -> tuple[int, bytes, bytes]:
    processo = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(prazo):
            saida, erro = await processo.communicate()
    finally:
        if processo.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                processo.kill()
            await processo.wait()
    return processo.returncode or 0, saida, erro


async def _consultar(pagina: str) -> dict[str, Any]:
    # Não aceitar comandos, perfis do navegador, cookies ou extratores genéricos.
    status, saida, erro = await _executar(
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-plugin-dirs",
        "--use-extractors",
        "Youtube,Vimeo",
        "--compat-options",
        "no-certifi",
        "--no-playlist",
        "--no-cache-dir",
        "--no-check-formats",
        "--skip-download",
        "--socket-timeout",
        "10",
        "--retries",
        "0",
        "--extractor-retries",
        "0",
        "--js-runtimes",
        "node",
        "--dump-single-json",
        "--",
        pagina,
        prazo=38,
    )
    if status:
        if b"429" in erro or b"too many requests" in erro.lower():
            raise LimiteExcedido(
                "A plataforma limitou as consultas deste servidor. Tente mais tarde."
            )
        raise RespostaInvalida("A plataforma não liberou formatos públicos para este servidor.")
    dados = json.loads(saida)
    if (
        not isinstance(dados, dict)
        or dados.get("_type", "video") != "video"
        or dados.get("is_live")
        or dados.get("live_status") in ("is_upcoming", "is_live", "post_live")
        or dados.get("has_drm")
    ):
        raise RespostaInvalida("Lives, estreias e vídeos protegidos não estão disponíveis.")
    return dados


@dataclass(frozen=True)
class Faixa:
    url: str = field(repr=False)
    tamanho: int | None
    agente: str
    idioma: str


@dataclass(frozen=True)
class Versao:
    resolucao: int
    fps: int
    codec: str
    faixas: tuple[Faixa, ...]

    @property
    def tamanho(self) -> int | None:
        if any(not f.tamanho for f in self.faixas):
            return None
        return sum(f.tamanho or 0 for f in self.faixas)

    def descrever(self, limite: int) -> dict[str, Any]:
        return {
            "resolucao": self.resolucao,
            "fps": self.fps,
            "codec": self.codec,
            "idioma": self.faixas[-1].idioma,
            "bytes": self.tamanho,
            "disponivel": (self.tamanho or 0) <= limite,
        }


def _aceita(f: dict[str, Any]) -> bool:
    p = urlsplit(f.get("url") or "")
    host = p.hostname or ""
    return (
        p.scheme == "https"
        and not p.username
        and p.port is None
        and any(host == d or host.endswith("." + d) for d in CDNS)
        and f.get("protocol") == "https"
        and not f.get("has_drm")
        and f.get("ext") in ("mp4", "m4a")
        and not f.get("fragments")
    )


def _faixa(f: dict[str, Any]) -> Faixa:
    tamanho = f.get("filesize")
    return Faixa(
        f["url"],
        tamanho if isinstance(tamanho, int) and tamanho > 0 else None,
        (f.get("http_headers") or {}).get("User-Agent", ""),
        f.get("language") or "",
    )


def _versoes(dados: dict[str, Any], limite: int) -> dict[int, Versao]:
    formatos = [f for f in dados.get("formats", []) if _aceita(f)]
    audios = [
        f for f in formatos if f.get("vcodec") == "none" and f.get("acodec") not in ("none", None)
    ]

    def idioma(f: dict[str, Any]) -> int:
        return int(f.get("language_preference") or 0)

    audio = max(audios, key=lambda f: (idioma(f), f.get("abr") or 0), default=None)
    opcoes: dict[int, Versao] = {}
    notas: dict[int, tuple[bool, int, int, bool, float]] = {}
    for f in formatos:
        if f.get("vcodec") in ("none", None) or not f.get("height"):
            continue
        # Em Shorts, 1080 x 1920 é 1080p.
        resolucao = min(int(f["height"]), int(f.get("width") or f["height"]))
        if resolucao <= 0:
            continue
        separado = f.get("acodec") in ("none", None)
        trilha = audio if separado else f
        if not trilha:
            continue
        codec = str(f["vcodec"]).split(".")[0]
        rotulo = {"avc1": "H.264", "av01": "AV1", "vp09": "VP9", "hvc1": "HEVC"}.get(
            codec, codec.upper()
        )
        faixas = (_faixa(f), _faixa(trilha)) if separado else (_faixa(f),)
        v = Versao(resolucao, round(f.get("fps") or 0), rotulo, faixas)
        nota = (
            (v.tamanho or 0) <= limite,
            idioma(trilha),
            v.fps,
            codec == "avc1",
            float(f.get("tbr") or 0),
        )
        if resolucao not in notas or nota > notas[resolucao]:
            opcoes[resolucao], notas[resolucao] = v, nota
    return opcoes


@dataclass
class Video:
    titulo: str
    autor: str
    duracao: int
    versoes: dict[int, Versao]
    criado: float = field(default_factory=monotonic)

    def publico(self, limite: int) -> dict[str, Any]:
        return {
            "titulo": self.titulo,
            "autor": self.autor,
            "duracao": self.duracao,
            "limite": limite,
            "versoes": [
                self.versoes[k].descrever(limite) for k in sorted(self.versoes, reverse=True)
            ],
        }


class Catalogo:
    """Cache curto por vídeo. Uma consulta por vez no plano gratuito."""

    def __init__(self) -> None:
        self.cache: dict[str, Video] = {}
        self.trava = asyncio.Lock()

    async def ler(self, pagina: str, cfg: Config) -> Video:
        pagina = canonica(pagina)
        async with ClienteSeguro(cfg) as cliente:
            await cliente.guarda.validar(pagina)
            if cfg.respeitar_robots and not await VerificadorRobots(cliente).permitido(pagina):
                raise BloqueadoPorRobots("A plataforma não permite consultar esta página.")
        self.cache = {k: v for k, v in self.cache.items() if monotonic() - v.criado < 300}
        if pagina in self.cache:
            return self.cache[pagina]
        if self.trava.locked():
            raise LimiteExcedido(
                "Outra consulta de vídeo em andamento. Tente de novo em instantes.", 10
            )
        async with self.trava:
            try:
                dados = await _consultar(pagina)
            except (TimeoutError, OSError, json.JSONDecodeError) as exc:
                raise ErroDeRede("A plataforma demorou para responder. Tente mais tarde.") from exc
            versoes = _versoes(dados, min(cfg.max_bytes_midia, cfg.max_bytes_total))
            if not versoes:
                raise RespostaInvalida("Nenhum MP4 público com áudio disponível para este vídeo.")
            video = Video(
                str(dados.get("title") or "Vídeo")[:240],
                str(dados.get("uploader") or "")[:120],
                int(dados.get("duration") or 0),
                versoes,
            )
            if len(self.cache) >= 32:
                self.cache.pop(next(iter(self.cache)))
            self.cache[pagina] = video
            return video


async def _salvar(cliente: ClienteSeguro, faixa: Faixa, destino: Path, teto: int) -> None:
    if teto <= 0 or (faixa.tamanho or 0) > teto:
        raise TamanhoExcedido("Escolha uma resolução menor.")
    headers = {"User-Agent": faixa.agente} if faixa.agente else {}
    # Faixas grandes podem ser entregues em partes. Confira os limites antes de anexar.
    with destino.open("wb") as arquivo:
        while True:
            inicio = arquivo.tell()
            if faixa.tamanho and faixa.tamanho > BLOCO:
                fim = min(inicio + BLOCO, faixa.tamanho) - 1
                headers["Range"] = f"bytes={inicio}-{fim}"
            resposta = await cliente.gravar(
                faixa.url, arquivo, max_bytes=teto - inicio, headers=headers
            )
            if resposta.status == 429:
                raise LimiteExcedido("A plataforma limitou o download. Tente mais tarde.")
            if resposta.status not in (200, 206) or not resposta.content_type.startswith(
                ("audio/", "video/", "application/octet-stream")
            ):
                raise RespostaInvalida(
                    "A plataforma não liberou o arquivo. Consulte o vídeo novamente."
                )
            if resposta.status == 200:
                if inicio or (faixa.tamanho and arquivo.tell() != faixa.tamanho):
                    raise RespostaInvalida("O arquivo recebido está incompleto.")
                break
            if (
                not faixa.tamanho
                or arquivo.tell() != min(inicio + BLOCO, faixa.tamanho)
                or resposta.intervalo != f"bytes {inicio}-{arquivo.tell() - 1}/{faixa.tamanho}"
            ):
                raise RespostaInvalida("Trecho de vídeo incompleto.")
            if arquivo.tell() == faixa.tamanho:
                break
    with destino.open("rb") as leitura:
        if leitura.read(8)[4:] != b"ftyp":
            raise RespostaInvalida("O conteúdo recebido não é MP4.")


async def preparar(versao: Versao, pasta: Path, cfg: Config) -> Path:
    limite = min(cfg.max_bytes_midia, cfg.max_bytes_total)
    if (versao.tamanho or 0) > limite:
        raise TamanhoExcedido("Esta versão excede o limite do servidor. Escolha uma menor.")
    entradas = []
    async with ClienteSeguro(cfg.com(tentativas=1)) as cliente:
        robots = VerificadorRobots(cliente) if cfg.respeitar_robots else None
        for i, faixa in enumerate(versao.faixas):
            if robots and not await robots.permitido(faixa.url):
                raise BloqueadoPorRobots("O servidor da mídia não permite o download.")
            destino = pasta / f"faixa-{i}.mp4"
            await _salvar(cliente, faixa, destino, limite)
            limite -= destino.stat().st_size
            entradas.append(destino)
    if len(entradas) == 1:
        return entradas[0]
    final = pasta / "video.mp4"
    # FFmpeg só lê os dois arquivos locais, sem URLs, listas ou recodificação.
    fontes = [
        arg
        for arq in entradas
        for arg in ("-protocol_whitelist", "file", "-f", "mov", "-i", str(arq))
    ]
    status, _, _ = await _executar(
        get_ffmpeg_exe(),
        "-nostdin",
        "-v",
        "error",
        *fontes,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(final),
        prazo=60,
    )
    if status or not final.exists():
        raise RespostaInvalida("Não foi possível juntar o vídeo e o áudio.")
    if final.stat().st_size > min(cfg.max_bytes_midia, cfg.max_bytes_total):
        raise TamanhoExcedido("O vídeo pronto excede o limite. Escolha uma resolução menor.")
    return final
