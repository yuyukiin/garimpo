"""Estruturas de dados do domínio (sem dependência de rede ou de interface)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from garimpo.formatos import Categoria, categoria_de


class Origem(StrEnum):
    """De onde a URL foi extraída."""

    IMG = "img"
    SRCSET = "srcset"
    PICTURE = "picture"
    LAZY = "lazy"
    OG = "og"
    TWITTER = "twitter"
    ICONE = "icone"
    CSS = "css"
    POSTER = "poster"
    PRELOAD = "preload"
    VIDEO = "video"
    AUDIO = "audio"
    LINK = "link"
    EMBED = "embed"
    JSONLD = "jsonld"
    SCRIPT = "script"


class Status(StrEnum):
    """Resultado final de cada arquivo no manifest."""

    OK = "ok"
    DUPLICADA = "duplicada"
    FILTRADA = "filtrada"
    BLOQUEADA_ROBOTS = "bloqueada_robots"
    ERRO = "erro"


@dataclass(slots=True)
class Variante:
    """Uma URL concreta de uma mídia, com o que se sabe sobre ela antes de baixar."""

    url: str
    origem: Origem
    largura: int | None = None
    altura: int | None = None
    densidade: float | None = None
    descritor: str | None = None
    formato: str | None = None
    bytes: int | None = None

    def completar_com(self, outra: Variante) -> None:
        """Preenche campos vazios com os de outra avistagem da mesma URL."""
        self.largura = self.largura if self.largura is not None else outra.largura
        self.altura = self.altura if self.altura is not None else outra.altura
        self.densidade = self.densidade if self.densidade is not None else outra.densidade
        self.descritor = self.descritor or outra.descritor
        self.formato = self.formato or outra.formato
        self.bytes = self.bytes if self.bytes is not None else outra.bytes

    def chave_ordenacao(self) -> tuple[int, int, float]:
        """Ordena do menor para o maior; medida desconhecida fica antes das conhecidas.

        A exceção é a imagem apontada por um link em volta da miniatura: sem medida declarada,
        ela é quase sempre a versão grande. Vídeo costuma informar só a altura (``720p``).
        """
        if self.largura is not None:
            return (1, self.largura, self.densidade or 1.0)
        if self.altura is not None:
            return (1, round(self.altura * 16 / 9), self.densidade or 1.0)
        return (2 if self.origem is Origem.LINK else 0, 0, self.densidade or 1.0)


@dataclass(slots=True)
class ItemMidia:
    """Uma mídia lógica da página, com suas variantes ordenadas da menor para a maior."""

    id: str
    variantes: list[Variante]
    alt: str | None = None
    origens: list[str] = field(default_factory=list)
    previa: str | None = None
    """Imagem de capa (``poster``) de um vídeo."""

    @property
    def categoria(self) -> Categoria:
        return categoria_de(self.maior.formato)

    @property
    def maior(self) -> Variante:
        return self.variantes[-1]

    @property
    def menor(self) -> Variante:
        return self.variantes[0]


@dataclass(slots=True)
class ResultadoVarredura:
    """Saída do ``scan``: a página analisada e os itens encontrados."""

    pagina: str
    titulo: str | None
    itens: list[ItemMidia]
    varrido_em: datetime
    avisos: list[str] = field(default_factory=list)

    @property
    def total_variantes(self) -> int:
        return sum(len(item.variantes) for item in self.itens)


@dataclass(slots=True, frozen=True)
class Alvo:
    """Uma URL escolhida para download, com o contexto que vai pro manifest."""

    url: str
    item_id: str | None = None
    origem: str | None = None
    alt: str | None = None
    formato: str | None = None


@dataclass(slots=True, frozen=True)
class InfoArquivo:
    """Metadados reais lidos do arquivo baixado."""

    formato: str
    largura: int | None = None
    altura: int | None = None


@dataclass(slots=True)
class Baixado:
    """Resultado bruto de um download, antes de ir pro pacote.

    Imagem fica em ``conteudo`` (memória); o resto, que pode ser grande, em ``caminho`` (disco).
    """

    indice: int
    alvo: Alvo
    status: Status
    concluido_em: datetime
    conteudo: bytes | None = None
    caminho: Path | None = None
    info: InfoArquivo | None = None
    content_type: str | None = None
    sha256: str | None = None
    erro: str | None = None

    @property
    def tamanho(self) -> int | None:
        if self.conteudo is not None:
            return len(self.conteudo)
        return self.caminho.stat().st_size if self.caminho is not None else None


@dataclass(slots=True)
class RegistroDownload:
    """Uma linha do manifest."""

    indice: int
    url: str
    status: Status
    baixado_em: str
    arquivo: str | None = None
    bytes: int | None = None
    sha256: str | None = None
    largura: int | None = None
    altura: int | None = None
    categoria: str | None = None
    formato: str | None = None
    content_type: str | None = None
    erro: str | None = None
    item_id: str | None = None
    origem: str | None = None
    alt: str | None = None
    duplicada_de: str | None = None


COLUNAS_MANIFEST: tuple[str, ...] = (
    "indice",
    "url",
    "arquivo",
    "bytes",
    "sha256",
    "largura",
    "altura",
    "categoria",
    "formato",
    "content_type",
    "baixado_em",
    "status",
    "erro",
    "item_id",
    "origem",
    "alt",
    "duplicada_de",
)


@dataclass(slots=True)
class Resumo:
    """Contagem consolidada de um download."""

    total: int = 0
    ok: int = 0
    duplicadas: int = 0
    filtradas: int = 0
    bloqueadas_robots: int = 0
    erros: int = 0
    bytes_total: int = 0
    duracao_s: float = 0.0
    arquivo_saida: str | None = None

    def contabilizar(self, registro: RegistroDownload) -> None:
        self.total += 1
        match registro.status:
            case Status.OK:
                self.ok += 1
                self.bytes_total += registro.bytes or 0
            case Status.DUPLICADA:
                self.duplicadas += 1
            case Status.FILTRADA:
                self.filtradas += 1
            case Status.BLOQUEADA_ROBOTS:
                self.bloqueadas_robots += 1
            case Status.ERRO:
                self.erros += 1
