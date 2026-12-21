"""Grava os arquivos validados (zip ou pasta) e gera ``manifest.json`` e ``manifest.csv``.

Decisões:

* deduplicação por **SHA-256 do conteúdo**: o mesmo arquivo servido por duas URLs entra
  uma vez só; a segunda vira ``status=duplicada`` apontando para o arquivo original;
* o que já é comprimido (jpg, mp4, pdf...) entra no zip com ``ZIP_STORED``, porque deflate só
  gastaria CPU; texto e os manifests usam ``ZIP_DEFLATED``;
* o manifest lista **todas** as URLs tentadas, inclusive erros e filtradas, para que o
  resultado seja auditável.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import shutil
import time
import zipfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Protocol

from garimpo import __version__
from garimpo.formatos import COMPRIMIVEIS, categoria_de
from garimpo.modelos import COLUNAS_MANIFEST, Baixado, RegistroDownload, Resumo, Status
from garimpo.nucleo.nomes import nome_arquivo

logger = logging.getLogger(__name__)

Modo = Literal["zip", "pasta"]


class _Destino(Protocol):
    def escrever(self, nome: str, dados: bytes, *, comprimir: bool) -> None: ...
    def copiar(self, nome: str, origem: Path, *, comprimir: bool) -> None: ...
    def fechar(self) -> None: ...


class _DestinoZip:
    def __init__(self, caminho: Path) -> None:
        self._zip = zipfile.ZipFile(caminho, "w")

    def escrever(self, nome: str, dados: bytes, *, comprimir: bool) -> None:
        metodo = zipfile.ZIP_DEFLATED if comprimir else zipfile.ZIP_STORED
        self._zip.writestr(nome, dados, compress_type=metodo)

    def copiar(self, nome: str, origem: Path, *, comprimir: bool) -> None:
        metodo = zipfile.ZIP_DEFLATED if comprimir else zipfile.ZIP_STORED
        self._zip.write(origem, nome, compress_type=metodo)

    def fechar(self) -> None:
        self._zip.close()


class _DestinoPasta:
    def __init__(self, pasta: Path) -> None:
        self._pasta = pasta
        self._pasta.mkdir(parents=True, exist_ok=True)

    def escrever(self, nome: str, dados: bytes, *, comprimir: bool) -> None:
        (self._pasta / nome).write_bytes(dados)

    def copiar(self, nome: str, origem: Path, *, comprimir: bool) -> None:
        shutil.copyfile(origem, self._pasta / nome)

    def fechar(self) -> None:
        return None


class Empacotador:
    """Consome resultados do :class:`Downloader` e produz a saída final.

    Uso::

        with Empacotador(destino, pagina=url, total_alvos=n) as pacote:
            for baixado in resultados:
                pacote.adicionar(baixado)
        pacote.resumo  # contagens finais
    """

    def __init__(
        self,
        destino: Path,
        *,
        pagina: str,
        total_alvos: int,
        modo: Modo = "zip",
        max_bytes_total: int | None = None,
        parametros: dict[str, Any] | None = None,
    ) -> None:
        self.destino = destino
        self._pagina = pagina
        self._parametros = parametros or {}
        self._max_bytes_total = max_bytes_total
        self._digitos = max(3, len(str(total_alvos)))
        self._saida: _Destino = _DestinoZip(destino) if modo == "zip" else _DestinoPasta(destino)
        self._por_hash: dict[str, str] = {}
        self._registros: list[RegistroDownload] = []
        self._inicio = time.perf_counter()
        self._gerado_em = _iso_agora()
        self.resumo = Resumo(arquivo_saida=str(destino))
        self._finalizado = False

    def __enter__(self) -> Empacotador:
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.finalizar()

    @property
    def registros(self) -> list[RegistroDownload]:
        return sorted(self._registros, key=lambda r: r.indice)

    def adicionar(self, baixado: Baixado) -> RegistroDownload:
        registro = self._registrar(baixado)
        if baixado.caminho is not None:
            baixado.caminho.unlink(missing_ok=True)
        self._registros.append(registro)
        self.resumo.contabilizar(registro)
        return registro

    def finalizar(self) -> Resumo:
        if self._finalizado:
            return self.resumo
        self._finalizado = True
        self.resumo.duracao_s = round(time.perf_counter() - self._inicio, 3)
        try:
            registros = self.registros
            self._saida.escrever("manifest.json", self._manifest_json(registros), comprimir=True)
            self._saida.escrever("manifest.csv", _manifest_csv(registros), comprimir=True)
        finally:
            self._saida.fechar()
        logger.info(
            "pacote pronto destino=%s ok=%d duplicadas=%d filtradas=%d robots=%d erros=%d bytes=%d",
            self.destino,
            self.resumo.ok,
            self.resumo.duplicadas,
            self.resumo.filtradas,
            self.resumo.bloqueadas_robots,
            self.resumo.erros,
            self.resumo.bytes_total,
        )
        return self.resumo

    # ------------------------------------------------------------------ internos

    def _registrar(self, baixado: Baixado) -> RegistroDownload:
        alvo, info = baixado.alvo, baixado.info
        registro = RegistroDownload(
            indice=baixado.indice,
            url=alvo.url,
            status=baixado.status,
            baixado_em=baixado.concluido_em.isoformat(timespec="seconds"),
            sha256=baixado.sha256,
            largura=info.largura if info else None,
            altura=info.altura if info else None,
            categoria=categoria_de(info.formato).value if info else None,
            formato=info.formato if info else None,
            content_type=baixado.content_type,
            erro=baixado.erro,
            item_id=alvo.item_id,
            origem=alvo.origem,
            alt=alt_limpo(alvo.alt),
        )
        tamanho = baixado.tamanho
        if baixado.status is not Status.OK or tamanho is None or info is None:
            return registro

        registro.bytes = tamanho
        assert baixado.sha256 is not None
        if original := self._por_hash.get(baixado.sha256):
            registro.status = Status.DUPLICADA
            registro.duplicada_de = original
            return registro

        if (
            self._max_bytes_total is not None
            and self.resumo.bytes_total + registro.bytes > self._max_bytes_total
        ):
            registro.status = Status.ERRO
            registro.erro = f"limite total de {self._max_bytes_total} bytes atingido"
            return registro

        nome = nome_arquivo(baixado.indice, alvo.url, info.formato, digitos=self._digitos)
        comprimir = info.formato in COMPRIMIVEIS
        if baixado.caminho is not None:
            self._saida.copiar(nome, baixado.caminho, comprimir=comprimir)
        elif baixado.conteudo is not None:
            self._saida.escrever(nome, baixado.conteudo, comprimir=comprimir)
        self._por_hash[baixado.sha256] = nome
        registro.arquivo = nome
        return registro

    def _manifest_json(self, registros: list[RegistroDownload]) -> bytes:
        documento = {
            "garimpo_versao": __version__,
            "pagina": self._pagina,
            "gerado_em": self._gerado_em,
            "parametros": self._parametros,
            "resumo": {k: v for k, v in asdict(self.resumo).items() if k != "arquivo_saida"},
            "arquivos": [asdict(r) for r in registros],
        }
        return json.dumps(documento, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def _manifest_csv(registros: list[RegistroDownload]) -> bytes:
    buffer = io.StringIO(newline="")
    escritor = csv.DictWriter(
        buffer, fieldnames=COLUNAS_MANIFEST, extrasaction="ignore", lineterminator="\n"
    )
    escritor.writeheader()
    for registro in registros:
        linha = {k: ("" if v is None else v) for k, v in asdict(registro).items()}
        escritor.writerow(linha)
    return buffer.getvalue().encode("utf-8")


def alt_limpo(alt: str | None) -> str | None:
    if alt is None:
        return None
    return " ".join(alt.split())[:300] or None


def _iso_agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
