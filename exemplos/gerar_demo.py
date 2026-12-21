"""Gera uma página de demonstração local com todos os casos que o Garimpo trata.

Uso (PowerShell ou bash, na raiz do repositório):

    python exemplos/gerar_demo.py
    python -m http.server 8765 --directory exemplos/demo
    garimpo baixar http://127.0.0.1:8765/ --permitir-rede-local

Imagens, áudio e documentos são gerados por código. O vídeo (``exemplos/midias``) é uma gravação da
própria abertura do Garimpo. Nada aqui tem direito autoral de terceiros.
"""

from __future__ import annotations

import math
import shutil
import wave
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

DESTINO = Path(__file__).parent / "demo"
MIDIAS = Path(__file__).parent / "midias"

PALETAS = {
    "pampa-roxo": ("#2a004d", "#d61cf5", "#ffd23f", "#18032a"),
    "por-do-sol": ("#3b1460", "#ff7a59", "#ffd23f", "#1f0736"),
    "madrugada": ("#0f0019", "#4b6cff", "#efe6f7", "#18032a"),
    "coxilha": ("#123b2a", "#2ecc71", "#ffd23f", "#0b2018"),
    "geada": ("#1d2b4d", "#9ad7ff", "#ffffff", "#101a33"),
    "brasa": ("#3a0a0a", "#ff5c7a", "#ffd23f", "#200505"),
}


def _rgb(cor: str) -> np.ndarray:
    return np.array([int(cor[i : i + 2], 16) for i in (1, 3, 5)], dtype=np.float32)


def paisagem(
    largura: int, altura: int, paleta: tuple[str, str, str, str], semente: int
) -> Image.Image:
    """Céu em degradê, sol com brilho e morros em camadas, com bordas suavizadas e grão leve."""
    ceu_topo, ceu_base, sol, morro = (_rgb(c) for c in paleta)
    rnd = np.random.default_rng(semente)
    ys, xs = np.mgrid[0:altura, 0:largura].astype(np.float32)
    t = (ys / max(1, altura - 1))[..., None]
    img = ceu_topo * (1 - t) + ceu_base * t

    # sol com halo (gaussiana) e disco suave
    cx, cy = largura * (0.3 + 0.4 * rnd.random()), altura * 0.44
    raio = altura * 0.13
    distancia = np.hypot(xs - cx, ys - cy)
    halo = np.exp(-((distancia / (raio * 3.2)) ** 2))[..., None] * 0.45
    disco = np.clip(raio - distancia + 0.5, 0, 1)[..., None]
    img = img * (1 - halo) + sol * halo
    img = img * (1 - disco) + sol * disco

    # estrelas discretas no alto do céu
    for _ in range(int(largura * altura / 9000)):
        sx, sy = int(rnd.random() * (largura - 2)), int(rnd.random() * altura * 0.45)
        img[sy : sy + 2, sx : sx + 2] += (255 - img[sy : sy + 2, sx : sx + 2]) * rnd.uniform(
            0.25, 0.7
        )

    # morros: borda antialiasada pela distância vertical até a curva
    for camada in range(3):
        base_y = altura * (0.6 + camada * 0.12)
        fase = rnd.random() * math.tau
        amplitude = altura * (0.06 + 0.025 * camada)
        frequencia = (1.2 + camada * 0.7) * math.tau / largura
        curva = (
            base_y
            + amplitude * np.sin(fase + xs * frequencia)
            + amplitude * 0.35 * np.sin(fase * 2 + xs * frequencia * 2.3)
        )
        cobertura = np.clip(ys - curva + 0.5, 0, 1)[..., None]
        nevoa = 0.55 - 0.2 * camada  # perspectiva atmosférica: morros do fundo mais claros
        cor = morro * (1 - nevoa) + ceu_base * nevoa
        img = img * (1 - cobertura) + cor * cobertura

    img += rnd.normal(0, 3.0, img.shape)  # grão, para parecer foto e não ilustração chapada
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


def icone_app(tamanho: int) -> Image.Image:
    """Ícone redondo simples (sol sobre o morro) para os favicons da página demo."""
    escala = 4
    t = tamanho * escala
    img = Image.new("RGBA", (t, t), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(img)
    desenho.rounded_rectangle((0, 0, t - 1, t - 1), radius=int(t * 0.22), fill=(42, 0, 77, 255))
    desenho.ellipse((t * 0.28, t * 0.2, t * 0.72, t * 0.64), fill=(255, 210, 63, 255))
    desenho.polygon(
        [(0, t * 0.78), (t * 0.35, t * 0.55), (t * 0.62, t * 0.72), (t, t * 0.5), (t, t), (0, t)],
        fill=(214, 28, 245, 255),
    )
    mascara = Image.new("L", (t, t), 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, t - 1, t - 1), radius=int(t * 0.22), fill=255)
    img.putalpha(mascara)
    return img.resize((tamanho, tamanho), Image.Resampling.LANCZOS)


def salvar(img: Image.Image, caminho: Path, **opcoes: object) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    formato = {"jpg": "JPEG", "png": "PNG", "webp": "WEBP", "gif": "GIF"}[caminho.suffix[1:]]
    if formato == "JPEG" and img.mode != "RGB":
        img = img.convert("RGB")
    img.save(caminho, format=formato, **opcoes)


def gravar_audio(caminho: Path, segundos: float = 12.0, taxa: int = 22_050) -> None:
    """Sinos em escala pentatônica: harmônicos desafinados que decaem, com um eco."""
    sorte = np.random.default_rng(8)
    som = np.zeros(int(segundos * taxa), dtype=np.float32)
    for inicio in np.arange(0.2, segundos - 3, 0.62):
        nota = 220 * 2 ** (sorte.choice([0, 2, 4, 7, 9, 12, 16]) / 12)
        t = np.arange(int(3 * taxa)) / taxa
        sino = sum(
            np.sin(math.tau * nota * parcial * t) * np.exp(-t * (1.6 + parcial)) / parcial
            for parcial in (1, 2.01, 2.99, 4.2)
        )
        i = int(inicio * taxa)
        som[i : i + sino.size] += sino * sorte.uniform(0.5, 1.0)
    atraso = int(0.31 * taxa)
    som[atraso:] += som[:-atraso] * 0.35
    amostras = (som / np.abs(som).max() * 0.85 * 32767).astype("<i2")
    with wave.open(str(caminho), "wb") as arquivo:
        arquivo.setnchannels(1)
        arquivo.setsampwidth(2)
        arquivo.setframerate(taxa)
        arquivo.writeframes(amostras.tobytes())


def gravar_docx(caminho: Path, paragrafos: list[str]) -> None:
    """O menor .docx que o Word abre: três XMLs num zip."""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    pacote = "http://schemas.openxmlformats.org/package/2006"
    oficio = "http://schemas.openxmlformats.org/officeDocument/2006"
    corpo = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragrafos)
    partes = {
        "[Content_Types].xml": f'<Types xmlns="{pacote}/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{pacote}/relationships"><Relationship Id="r1" '
        f'Type="{oficio}/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'<w:document xmlns:w="{w}"><w:body>{corpo}</w:body></w:document>',
    }
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as arquivo:
        for nome, xml in partes.items():
            arquivo.writestr(nome, '<?xml version="1.0" encoding="UTF-8"?>' + xml)


def gerar_midias(destino: Path) -> None:
    docs, midia = destino / "docs", destino / "midia"
    docs.mkdir(parents=True)
    midia.mkdir()
    for video in MIDIAS.glob("*.mp4"):
        shutil.copy(video, midia / video.name)
    gravar_audio(midia / "sinos.wav")

    paginas = [paisagem(1240, 1754, paleta, 60 + i) for i, paleta in enumerate(PALETAS.values())]
    paginas[0].save(docs / "catalogo.pdf", save_all=True, append_images=paginas[1:], quality=80)
    (docs / "fotos.csv").write_text(
        "foto,largura,altura\n" + "".join(f"{nome},1600,1000\n" for nome in PALETAS),
        encoding="utf-8",
    )
    gravar_docx(docs / "roteiro.docx", ["Roteiro da galeria", "Comece pela madrugada azul."])
    with zipfile.ZipFile(docs / "tudo.zip", "w") as arquivo:
        for nome in ("catalogo.pdf", "fotos.csv", "roteiro.docx"):
            arquivo.write(docs / nome, nome)


def gerar(destino: Path = DESTINO) -> Path:
    if destino.exists():
        shutil.rmtree(destino)
    gerar_midias(destino)
    img = destino / "img"

    # Hero: <picture> com webp + jpg em 3 larguras
    hero = paisagem(1920, 1080, PALETAS["pampa-roxo"], 1)
    for w in (480, 960, 1920):
        versao = hero.resize((w, w * 9 // 16), Image.Resampling.LANCZOS)
        salvar(versao, img / f"hero-{w}w.jpg", quality=88)
        salvar(versao, img / f"hero-{w}w.webp", quality=85)

    # Galeria: srcset com 3 tamanhos cada
    nomes = ["por-do-sol", "madrugada", "coxilha", "geada", "brasa"]
    for i, nome in enumerate(nomes, start=2):
        grande = paisagem(1600, 1000, PALETAS[nome], i)
        for w in (400, 800, 1600):
            salvar(
                grande.resize((w, w * 10 // 16), Image.Resampling.LANCZOS),
                img / f"{nome}-{w}w.jpg",
                quality=86,
            )

    # Lazy-load (data-src / data-srcset)
    lazy = paisagem(1200, 800, PALETAS["madrugada"], 42)
    salvar(lazy.resize((600, 400), Image.Resampling.LANCZOS), img / "lazy-600.webp", quality=85)
    salvar(lazy, img / "lazy-1200.webp", quality=85)

    # Mesmo conteúdo em duas URLs → deduplicação por hash
    salvar(paisagem(800, 500, PALETAS["brasa"], 7), img / "repetida.png")
    shutil.copy(img / "repetida.png", img / "repetida-copia.png")

    # background-image em style inline e poster de vídeo
    salvar(paisagem(1440, 360, PALETAS["por-do-sol"], 99), img / "banner-fundo.jpg", quality=85)
    salvar(paisagem(1280, 720, PALETAS["coxilha"], 5), img / "video-capa.jpg", quality=85)

    # Pixel de rastreio 1x1 e ícones
    salvar(Image.new("RGBA", (1, 1), (0, 0, 0, 0)), img / "pixel.gif")
    for t in (16, 32, 180):
        nome_icone = "apple-touch-icon.png" if t == 180 else f"favicon-{t}x{t}.png"
        salvar(icone_app(t), destino / nome_icone)

    # SVG, imagem "quebrada" (HTML com extensão .jpg) e área proibida pelo robots.txt
    (img / "logo.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="64" viewBox="0 0 240 64">'
        '<rect width="240" height="64" fill="#2a004d"/>'
        '<text x="20" y="42" font-family="Inter, Segoe UI, sans-serif" font-weight="700" font-size="28" fill="#f0abfc">Pampa Fotos</text></svg>',
        encoding="utf-8",
    )
    (img / "quebrada.jpg").write_text("<html><body>404 disfarçado</body></html>", encoding="utf-8")
    salvar(
        paisagem(600, 400, PALETAS["geada"], 13), destino / "privado" / "rascunho.jpg", quality=80
    )

    (destino / "robots.txt").write_text("User-agent: *\nDisallow: /privado/\n", encoding="utf-8")
    (destino / "index.html").write_text(HTML, encoding="utf-8")
    (destino / "spa.html").write_text(HTML_SPA, encoding="utf-8")
    total = sum(1 for p in destino.rglob("*") if p.is_file())
    print(f"demo gerada em {destino} ({total} arquivos)")
    return destino


HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>Galeria do Pampa</title>
  <meta property="og:image" content="img/hero-1920w.jpg">
  <meta property="og:image:width" content="1920">
  <meta property="og:image:height" content="1080">
  <meta name="twitter:image" content="img/hero-1920w.jpg">
  <link rel="icon" href="favicon-16x16.png" sizes="16x16">
  <link rel="icon" href="favicon-32x32.png" sizes="32x32">
  <link rel="apple-touch-icon" href="apple-touch-icon.png" sizes="180x180">
  <style>
    body { font-family: monospace; background: #0f0019; color: #efe6f7; margin: 0; padding: 24px; }
    img { max-width: 100%; display: block; }
    .grade { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
    .banner { height: 120px; background-size: cover; margin: 16px 0; }
  </style>
</head>
<body>
  <img src="img/logo.svg" alt="Logo Pampa Fotos" width="240" height="64">
  <h1>Galeria do Pampa</h1>

  <picture>
    <source type="image/webp" srcset="img/hero-480w.webp 480w, img/hero-960w.webp 960w, img/hero-1920w.webp 1920w">
    <img src="img/hero-960w.jpg" srcset="img/hero-480w.jpg 480w, img/hero-960w.jpg 960w, img/hero-1920w.jpg 1920w"
         sizes="100vw" alt="Pôr do sol roxo sobre as coxilhas">
  </picture>

  <div class="banner" style="background-image: url('img/banner-fundo.jpg')" aria-label="Banner do pôr do sol"></div>

  <div class="grade">
    <img src="img/por-do-sol-400w.jpg" srcset="img/por-do-sol-400w.jpg 400w, img/por-do-sol-800w.jpg 800w, img/por-do-sol-1600w.jpg 1600w" alt="Pôr do sol laranja">
    <img src="img/madrugada-400w.jpg" srcset="img/madrugada-400w.jpg 400w, img/madrugada-800w.jpg 800w, img/madrugada-1600w.jpg 1600w" alt="Madrugada azul">
    <img src="img/coxilha-400w.jpg" srcset="img/coxilha-400w.jpg 400w, img/coxilha-800w.jpg 800w, img/coxilha-1600w.jpg 1600w" alt="Coxilha verde">
    <img src="img/geada-400w.jpg" srcset="img/geada-400w.jpg 400w, img/geada-800w.jpg 800w, img/geada-1600w.jpg 1600w" alt="Manhã de geada">
    <img src="img/brasa-400w.jpg" srcset="img/brasa-400w.jpg 400w, img/brasa-800w.jpg 800w, img/brasa-1600w.jpg 1600w" alt="Céu cor de brasa">
    <img src="data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="
         data-src="img/lazy-600.webp" data-srcset="img/lazy-600.webp 600w, img/lazy-1200.webp 1200w" alt="Carregada com lazy-load">
    <img src="img/repetida.png" alt="Imagem original">
    <img src="img/repetida-copia.png" alt="Mesma imagem, outra URL">
    <img src="img/quebrada.jpg" alt="Link quebrado">
    <img src="privado/rascunho.jpg" alt="Pasta bloqueada no robots.txt">
  </div>

  <h2>Para levar</h2>
  <video controls width="640" height="360" title="Entrando no geodo">
    <source src="midia/geodo-720p.mp4" type="video/mp4" size="720">
    <source src="midia/geodo-360p.mp4" type="video/mp4" size="360">
  </video>
  <video poster="img/video-capa.jpg" width="320" height="180"></video>
  <audio controls src="midia/sinos.wav" title="Sinos na coxilha"></audio>
  <ul>
    <li><a href="docs/catalogo.pdf">Catálogo da exposição</a></li>
    <li><a href="docs/fotos.csv">Lista de fotos</a></li>
    <li><a href="docs/roteiro.docx">Roteiro da visita</a></li>
    <li><a href="docs/tudo.zip">Todos os documentos</a></li>
  </ul>
  <img src="img/pixel.gif" width="1" height="1" alt="">
</body>
</html>
"""

# Página "estilo SPA": as imagens só existem depois que o JavaScript roda.
# Serve para ver o estado vazio do Garimpo (ele lê o HTML, não executa JS).
HTML_SPA = """<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="utf-8"><title>Galeria carregada por JavaScript</title></head>
<body>
  <div id="app">Carregando galeria…</div>
  <script>
    fetch("img/").catch(() => null);
    document.getElementById("app").innerHTML = '<img src="img/coxilha-800w.jpg" alt="Coxilha">';
  </script>
</body>
</html>
"""

if __name__ == "__main__":
    gerar()
