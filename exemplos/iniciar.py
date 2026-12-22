"""Entrada da distribuição portátil. A interface só escuta no próprio computador."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn
from imageio_ffmpeg import get_ffmpeg_exe

from garimpo.interfaces.api import PASTA_WEB, criar_app

PORTA = 8764
ENDERECO = f"http://127.0.0.1:{PORTA}/"


def abrir() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", PORTA))
        print(f"Garimpo em {ENDERECO}  |  Feche esta janela para encerrar.", flush=True)
        app = criar_app()
        threading.Timer(1.5, webbrowser.open, args=(ENDERECO,)).start()
        servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORTA))
        servidor.run(sockets=[s])


if __name__ == "__main__":
    if "--teste" in sys.argv:
        from fastapi.testclient import TestClient

        exe = Path(sys.executable)
        os.environ["PATH"] = str(exe.parent) + os.pathsep + os.environ.get("PATH", "")
        subprocess.run([str(exe), "-m", "yt_dlp", "--version"], check=True)
        subprocess.run([str(exe.parent / "node.exe"), "--version"], check=True)
        subprocess.run([get_ffmpeg_exe(), "-version"], check=True)
        with TestClient(criar_app()) as app:
            assert app.get("/api/saude").status_code == 200
            assert app.get("/static/js/video.js").status_code == 200
            assert (PASTA_WEB / "index.html").is_file()
    else:
        abrir()
