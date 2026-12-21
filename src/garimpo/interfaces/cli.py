"""CLI do Garimpo (Typer + Rich).

Exemplos::

    garimpo scan https://exemplo.com
    garimpo scan https://exemplo.com --json > itens.json
    garimpo baixar https://exemplo.com --qualidade max --min-largura 200 --saida ./fotos
    garimpo baixar https://exemplo.com --so documento,video
    garimpo web
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Coroutine
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, TypeVar
from urllib.parse import urlsplit

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table

from garimpo import __version__
from garimpo.config import Config
from garimpo.erros import GarimpoErro
from garimpo.formatos import Categoria
from garimpo.log import configurar_logs
from garimpo.modelos import Alvo, Baixado, ItemMidia, ResultadoVarredura, Resumo, Status
from garimpo.nucleo import servico
from garimpo.nucleo.nomes import sanitizar
from garimpo.nucleo.qualidade import Filtro, Qualidade

app = typer.Typer(
    name="garimpo",
    help="Encontra imagens, vídeos, áudios e documentos de uma página e baixa na qualidade que você quiser.",
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode="rich",
)
console = Console()
erro_console = Console(stderr=True)

T = TypeVar("T")

COR_STATUS = {
    Status.OK: "green",
    Status.DUPLICADA: "yellow",
    Status.FILTRADA: "cyan",
    Status.BLOQUEADA_ROBOTS: "magenta",
    Status.ERRO: "red",
}

# ---------------------------------------------------------------- opções compartilhadas

OpcaoIgnorarRobots = Annotated[
    bool,
    typer.Option("--ignorar-robots", help="Não consulta o robots.txt (use só com autorização)."),
]
OpcaoRedeLocal = Annotated[
    bool,
    typer.Option(
        "--permitir-rede-local",
        help="Desliga a proteção SSRF para acessar localhost/rede privada (ex.: testar a página demo).",
    ),
]
OpcaoSondar = Annotated[
    bool,
    typer.Option(
        "--sondar", help="Mede o tamanho real de imagens sem medida no HTML (Range request)."
    ),
]
OpcaoTimeout = Annotated[
    float, typer.Option("--timeout", min=1, help="Timeout por requisição, em segundos.")
]


def criar_config(
    *,
    ignorar_robots: bool = False,
    permitir_rede_local: bool = False,
    timeout: float | None = None,
    concorrencia: int | None = None,
) -> Config:
    """Ponto único de criação da config na CLI (os testes substituem esta função)."""
    config = Config.do_ambiente().com(
        respeitar_robots=not ignorar_robots,
        permitir_rede_local=permitir_rede_local,
    )
    if timeout is not None:
        config = config.com(timeout=timeout)
    if concorrencia is not None:
        config = config.com(concorrencia=concorrencia)
    return config


def _versao(mostrar: bool) -> None:
    if mostrar:
        console.print(f"garimpo {__version__}")
        raise typer.Exit()


@app.callback()
def principal(
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Logs detalhados (DEBUG).")
    ] = False,
    silencioso: Annotated[
        bool, typer.Option("--silencioso", "-s", help="Só mostra avisos e erros.")
    ] = False,
    versao: Annotated[
        bool,
        typer.Option("--versao", callback=_versao, is_eager=True, help="Mostra a versão e sai."),
    ] = False,
) -> None:
    nivel = logging.DEBUG if verbose else logging.WARNING if silencioso else logging.INFO
    configurar_logs(nivel, usar_rich=True)


# ---------------------------------------------------------------- comandos


@app.command()
def scan(
    url: Annotated[str, typer.Argument(help="Link da página.")],
    json_saida: Annotated[
        bool, typer.Option("--json", help="Imprime o resultado como JSON (stdout).")
    ] = False,
    sondar: OpcaoSondar = False,
    ignorar_robots: OpcaoIgnorarRobots = False,
    permitir_rede_local: OpcaoRedeLocal = False,
    timeout: OpcaoTimeout = 15.0,
) -> None:
    """Lista as mídias da página numa tabela (não baixa nada)."""
    config = criar_config(
        ignorar_robots=ignorar_robots, permitir_rede_local=permitir_rede_local, timeout=timeout
    )
    resultado = _executar(servico.varrer(url, config, sondar=sondar))

    if json_saida:
        typer.echo(
            json.dumps(_varredura_para_dict(resultado), ensure_ascii=False, indent=2, default=str)
        )
        return

    console.print(_tabela_itens(resultado))
    for aviso in resultado.avisos:
        console.print(f"[yellow]![/] {aviso}")
    console.print(
        f"[bold green]✔[/] {len(resultado.itens)} itens, {resultado.total_variantes} variantes "
        f"em [link={resultado.pagina}]{resultado.pagina}[/link]"
    )


@app.command()
def baixar(
    url: Annotated[str, typer.Argument(help="Link da página.")],
    qualidade: Annotated[
        Qualidade,
        typer.Option(
            "--qualidade", "-q", case_sensitive=False, help="Versão escolhida em cada item."
        ),
    ] = Qualidade.MAX,
    min_largura: Annotated[
        int, typer.Option("--min-largura", min=0, help="Ignora imagens mais estreitas (px).")
    ] = 0,
    min_altura: Annotated[
        int, typer.Option("--min-altura", min=0, help="Ignora imagens mais baixas (px).")
    ] = 0,
    tipos: Annotated[
        str | None,
        typer.Option(
            "--tipos", "-t", help="Formatos aceitos, separados por vírgula (ex.: jpg,png,webp)."
        ),
    ] = None,
    so: Annotated[
        str | None,
        typer.Option("--so", help="Só estas categorias: imagem, video, audio, documento, arquivo."),
    ] = None,
    saida: Annotated[
        Path, typer.Option("--saida", "-o", help="Pasta onde o .zip (ou os arquivos) vão ficar.")
    ] = Path(),
    sem_zip: Annotated[
        bool,
        typer.Option("--sem-zip", help="Grava os arquivos soltos numa subpasta em vez do .zip."),
    ] = False,
    concorrencia: Annotated[
        int, typer.Option("--concorrencia", "-c", min=1, max=64, help="Downloads simultâneos.")
    ] = 8,
    sondar: OpcaoSondar = False,
    ignorar_robots: OpcaoIgnorarRobots = False,
    permitir_rede_local: OpcaoRedeLocal = False,
    timeout: OpcaoTimeout = 15.0,
) -> None:
    """Varre a página e baixa uma versão de cada item num .zip com manifest."""
    categorias = _categorias(so)
    try:
        filtro = Filtro.criar(min_largura, min_altura, [tipos] if tipos else None, categorias)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--tipos") from exc

    config = criar_config(
        ignorar_robots=ignorar_robots,
        permitir_rede_local=permitir_rede_local,
        timeout=timeout,
        concorrencia=concorrencia,
    )
    destino = _caminho_saida(saida, url, sem_zip)

    with Progress(
        TextColumn("[bold magenta]garimpando[/]"),
        BarColumn(complete_style="magenta"),
        MofNCompleteColumn(),
        TextColumn("[dim]{task.fields[ultimo]}"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    ) as progresso:
        tarefa = progresso.add_task("baixar", total=None, ultimo="varrendo a página...")

        def ao_varrer(varredura: ResultadoVarredura, alvos: list[Alvo]) -> None:
            progresso.update(
                tarefa, total=len(alvos), ultimo=f"{len(varredura.itens)} itens encontrados"
            )

        def ao_progredir(baixado: Baixado) -> None:
            progresso.update(
                tarefa,
                advance=1,
                ultimo=f"{baixado.status.value} {_encurtar(baixado.alvo.url, 50)}",
            )

        resultado = _executar(
            servico.garimpar(
                url,
                destino,
                config,
                qualidade=qualidade,
                filtro=filtro,
                modo="pasta" if sem_zip else "zip",
                sondar=sondar,
                ao_varrer=ao_varrer,
                ao_progredir=ao_progredir,
            )
        )

    resumo = resultado.resumo
    console.print(_tabela_resumo(resultado.varredura.pagina, resumo, destino))
    if resumo.erros:
        console.print(
            f"[yellow]![/] {resumo.erros} falha(s): veja a coluna status/erro do manifest.csv"
        )
    if resumo.ok == 0:
        raise typer.Exit(code=1)


@app.command()
def web(
    host: Annotated[str, typer.Option("--host", help="Endereço de escuta.")] = "127.0.0.1",
    porta: Annotated[int, typer.Option("--porta", "-p", min=1, max=65535)] = 8000,
    permitir_rede_local: OpcaoRedeLocal = False,
) -> None:
    """Sobe a interface web em http://127.0.0.1:8000."""
    import os

    import uvicorn

    if permitir_rede_local:
        os.environ["GARIMPO_PERMITIR_REDE_LOCAL"] = "1"
    console.print(
        f"[bold magenta]garimpo web[/] rodando em [link]http://{host}:{porta}[/link] (Ctrl+C para sair)"
    )
    uvicorn.run(
        "garimpo.interfaces.api:criar_app", factory=True, host=host, port=porta, log_level="info"
    )


# ---------------------------------------------------------------- utilitários


def _executar(corrotina: Coroutine[Any, Any, T]) -> T:
    """Roda a corrotina e traduz erros do domínio numa mensagem amigável + exit code 1."""
    try:
        return asyncio.run(corrotina)
    except GarimpoErro as exc:
        erro_console.print(f"[bold red]✖ {type(exc).__name__}:[/] {exc}")
        raise typer.Exit(code=1) from exc
    except KeyboardInterrupt as exc:
        erro_console.print("[yellow]interrompido[/]")
        raise typer.Exit(code=130) from exc


def _categorias(texto: str | None) -> list[Categoria] | None:
    if not texto:
        return None
    try:
        return [Categoria(parte.strip().lower()) for parte in texto.split(",") if parte.strip()]
    except ValueError as exc:
        opcoes = ", ".join(Categoria)
        raise typer.BadParameter(f"{exc} (use {opcoes})", param_hint="--so") from exc


def _caminho_saida(pasta: Path, url: str, sem_zip: bool) -> Path:
    host = sanitizar(urlsplit(url if "://" in url else f"https://{url}").hostname or "pagina", 40)
    carimbo = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    nome = f"garimpo-{host}-{carimbo}"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta / (nome if sem_zip else f"{nome}.zip")


def _origem(url: str) -> str:
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc}"


def _encurtar(texto: str, limite: int) -> str:
    return texto if len(texto) <= limite else f"…{texto[-(limite - 1) :]}"


def _medidas(largura: int | None, altura: int | None) -> str:
    if largura is None and altura is None:
        return "[dim]?[/]"
    return f"{largura or '?'}×{altura or '?'}"


def _tabela_itens(resultado: ResultadoVarredura) -> Table:
    tabela = Table(
        title=f"[bold magenta]{resultado.titulo or resultado.pagina}[/]",
        header_style="bold yellow",
        border_style="magenta",
        show_lines=False,
    )
    tabela.add_column("#", justify="right", style="dim")
    tabela.add_column("tipo")
    tabela.add_column("origens", no_wrap=True, max_width=22, overflow="ellipsis")
    tabela.add_column("var.", justify="right")
    tabela.add_column("maior", justify="right")
    tabela.add_column("fmt")
    tabela.add_column("nome", max_width=26, overflow="ellipsis", no_wrap=True)
    tabela.add_column("url da maior variante", overflow="fold", ratio=1)
    origem_pagina = _origem(resultado.pagina)
    for posicao, item in enumerate(resultado.itens, start=1):
        maior = item.maior
        tabela.add_row(
            str(posicao),
            item.categoria.value,
            ",".join(item.origens),
            str(len(item.variantes)),
            _medidas(maior.largura, maior.altura),
            maior.formato or "?",
            item.alt or "",
            maior.url.removeprefix(origem_pagina)
            if maior.url.startswith(origem_pagina + "/")
            else maior.url,
        )
    return tabela


def _tabela_resumo(pagina: str, resumo: Resumo, destino: Path) -> Table:
    tabela = Table(title="[bold magenta]resumo[/]", show_header=False, border_style="magenta")
    tabela.add_column(style="yellow")
    tabela.add_column(justify="right")
    linhas = [
        ("página", pagina),
        ("baixados", f"[green]{resumo.ok}[/]"),
        ("duplicados (hash)", str(resumo.duplicadas)),
        ("filtrados", str(resumo.filtradas)),
        ("bloqueados robots.txt", str(resumo.bloqueadas_robots)),
        ("erros", f"[red]{resumo.erros}[/]" if resumo.erros else "0"),
        ("tamanho", _bytes_legiveis(resumo.bytes_total)),
        ("tempo", f"{resumo.duracao_s:.1f}s"),
        ("saída", str(destino)),
    ]
    for chave, valor in linhas:
        tabela.add_row(chave, valor)
    return tabela


def _bytes_legiveis(n: int) -> str:
    valor = float(n)
    for unidade in ("B", "KB", "MB", "GB"):
        if valor < 1024 or unidade == "GB":
            return f"{valor:.0f} {unidade}" if unidade == "B" else f"{valor:.1f} {unidade}"
        valor /= 1024
    return f"{n} B"  # pragma: no cover


def _item_para_dict(item: ItemMidia) -> dict[str, Any]:
    return {
        "id": item.id,
        "categoria": item.categoria.value,
        "alt": item.alt,
        "previa": item.previa,
        "origens": item.origens,
        "variantes": [asdict(v) for v in item.variantes],
    }


def _varredura_para_dict(resultado: ResultadoVarredura) -> dict[str, Any]:
    return {
        "pagina": resultado.pagina,
        "titulo": resultado.titulo,
        "varrido_em": resultado.varrido_em.isoformat(timespec="seconds"),
        "total_itens": len(resultado.itens),
        "total_variantes": resultado.total_variantes,
        "avisos": resultado.avisos,
        "itens": [_item_para_dict(item) for item in resultado.itens],
    }
