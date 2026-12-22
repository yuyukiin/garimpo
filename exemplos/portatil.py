"""Empacota o Python e o Node dos instaladores oficiais do runner Windows x64."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def montar(pasta: Path) -> None:
    python = Path(sys.base_prefix)
    runtime = pasta / "runtime"
    runtime.mkdir(parents=True)
    for nome in ("python.exe", "LICENSE.txt", "python*.dll", "vcruntime*.dll"):
        for arq in python.glob(nome):
            shutil.copy2(arq, runtime)
    ignorar = shutil.ignore_patterns(
        "site-packages", "__pycache__", "*.pyc", "test", "idlelib", "ensurepip", "tkinter"
    )
    for nome in ("Lib", "DLLs"):
        shutil.copytree(python / nome, runtime / nome, ignore=ignorar)
    (runtime / "python._pth").write_text(".\nLib\nDLLs\nLib/site-packages\n", encoding="ascii")
    node = Path(shutil.which("node") or "").resolve(strict=True)
    shutil.copy2(node, runtime / "node.exe")
    licenca = next(f for f in node.parent.glob("LICENSE*") if f.is_file())
    shutil.copy2(licenca, runtime / "LICENSE-node.txt")
    pacotes = runtime / "Lib/site-packages"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-compile",
            "--ignore-installed",
            "--target",
            str(pacotes),
            str(RAIZ),
        ],
        check=True,
    )
    # Os atalhos do pip apontam para o runner. A distribuição usa os módulos diretamente.
    for sub in ("bin", "Scripts"):
        shutil.rmtree(pacotes / sub, ignore_errors=True)
    shutil.copy2(RAIZ / "exemplos/iniciar.py", runtime)
    (pasta / "Abrir Garimpo.cmd").write_text(
        '@echo off\ncd /d "%~dp0runtime" || exit /b 1\n'
        'set "PATH=%CD%;%PATH%"\npython.exe iniciar.py\nif errorlevel 1 pause\n',
        encoding="ascii",
    )
    shutil.copy2(RAIZ / "LICENSE", pasta / "LICENSE-Garimpo.txt")
    # Confere o mesmo Python, os binários e os arquivos web que irão no ZIP.
    subprocess.run([str(runtime / "python.exe"), "iniciar.py", "--teste"], cwd=runtime, check=True)


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("Gere o pacote em um runner Windows x64.")
    with tempfile.TemporaryDirectory() as tmp:
        destino = Path(tmp) / "Garimpo"
        montar(destino)
        shutil.make_archive("Garimpo-Windows", "zip", tmp)
