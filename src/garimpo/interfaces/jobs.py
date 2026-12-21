"""Downloads em segundo plano para a interface web.

O ``POST /api/downloads`` cria um *job* e responde na hora; o front acompanha o
progresso com ``GET /api/downloads/{id}`` e, no fim, baixa o zip e os manifests.

É um gerenciador em memória, de propósito simples: serve a um usuário local. Jobs
terminados expiram depois de ``ttl_s`` e os arquivos temporários são apagados.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from garimpo.config import Config
from garimpo.erros import GarimpoErro
from garimpo.modelos import Alvo, Baixado, Status
from garimpo.nucleo import servico
from garimpo.nucleo.qualidade import Filtro

logger = logging.getLogger(__name__)

EstadoJob = Literal["rodando", "concluido", "erro"]
MAX_FALHAS_LISTADAS = 200


@dataclass(slots=True)
class Job:
    id: str
    pagina: str
    total: int
    caminho: Path
    estado: EstadoJob = "rodando"
    feitos: int = 0
    contagem: dict[str, int] = field(default_factory=lambda: {s.value: 0 for s in Status})
    ultimo: str | None = None
    falhas: list[dict[str, str]] = field(default_factory=list)
    resumo: dict[str, Any] | None = None
    erro: str | None = None
    criado_em: float = field(default_factory=time.monotonic)
    terminado_em: float | None = None
    tarefa: asyncio.Task[None] | None = field(default=None, repr=False)

    def registrar(self, baixado: Baixado) -> None:
        self.feitos += 1
        self.contagem[baixado.status.value] += 1
        self.ultimo = baixado.alvo.url
        falhou = baixado.status in (Status.ERRO, Status.BLOQUEADA_ROBOTS)
        if falhou and len(self.falhas) < MAX_FALHAS_LISTADAS:
            motivo = (
                "bloqueado pelo robots.txt"
                if baixado.status is Status.BLOQUEADA_ROBOTS
                else baixado.erro
            )
            self.falhas.append({"url": baixado.alvo.url, "erro": motivo or "erro"})

    def publico(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "estado": self.estado,
            "pagina": self.pagina,
            "total": self.total,
            "feitos": self.feitos,
            "contagem": self.contagem,
            "ultimo": self.ultimo,
            "falhas": self.falhas,
            "resumo": self.resumo,
            "erro": self.erro,
        }


class GerenciadorDownloads:
    def __init__(self, ttl_s: float = 30 * 60) -> None:
        self._jobs: dict[str, Job] = {}
        self._ttl_s = ttl_s

    def criar(
        self,
        alvos: Sequence[Alvo],
        config: Config,
        *,
        pagina: str,
        filtro: Filtro,
        parametros: dict[str, Any],
    ) -> Job:
        self.limpar_expirados()
        identificador = uuid4().hex
        job = Job(
            id=identificador,
            pagina=pagina,
            total=len(alvos),
            caminho=Path(tempfile.gettempdir()) / f"garimpo-{identificador}.zip",
        )
        job.tarefa = asyncio.create_task(
            self._executar(job, alvos, config, filtro, parametros), name=f"job-{identificador}"
        )
        self._jobs[identificador] = job
        logger.info("job criado id=%s arquivos=%d", identificador, len(alvos))
        return job

    def ativos(self) -> int:
        """Quantos jobs ainda estão rodando."""
        return sum(1 for job in self._jobs.values() if job.estado == "rodando")

    def obter(self, identificador: str) -> Job | None:
        return self._jobs.get(identificador)

    async def _executar(
        self,
        job: Job,
        alvos: Sequence[Alvo],
        config: Config,
        filtro: Filtro,
        parametros: dict[str, Any],
    ) -> None:
        try:
            resumo = await servico.baixar(
                alvos,
                job.caminho,
                config,
                pagina=job.pagina,
                filtro=filtro,
                parametros=parametros,
                ao_progredir=job.registrar,
            )
            job.resumo = {k: v for k, v in asdict(resumo).items() if k != "arquivo_saida"}
            job.estado = "concluido"
        except GarimpoErro as exc:
            job.estado, job.erro = "erro", f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            logger.exception("job %s falhou", job.id)
            job.estado, job.erro = "erro", f"erro inesperado: {type(exc).__name__}"
        finally:
            job.terminado_em = time.monotonic()
            logger.info("job terminado id=%s estado=%s", job.id, job.estado)

    def limpar_expirados(self) -> None:
        agora = time.monotonic()
        for identificador, job in list(self._jobs.items()):
            if job.terminado_em is not None and agora - job.terminado_em > self._ttl_s:
                job.caminho.unlink(missing_ok=True)
                del self._jobs[identificador]

    async def encerrar(self) -> None:
        for job in self._jobs.values():
            if job.tarefa is not None and not job.tarefa.done():
                job.tarefa.cancel()
        await asyncio.gather(
            *(j.tarefa for j in self._jobs.values() if j.tarefa is not None), return_exceptions=True
        )
        for job in self._jobs.values():
            job.caminho.unlink(missing_ok=True)
        self._jobs.clear()
