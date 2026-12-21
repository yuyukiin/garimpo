"""Validação do conteúdo baixado: só passa o que realmente é o arquivo prometido.

O content-type do servidor não é confiável (há CDNs que mandam ``octet-stream`` e
páginas de erro servidas como ``image/jpeg``). Por isso o arquivo é aberto e decodificado
pelo Pillow; SVG, que o Pillow não lê, é validado como XML com parser seguro. Vídeo, áudio e
documento são conferidos pela assinatura nos primeiros bytes.

Essas funções são CPU-bound: o downloader as roda em ``asyncio.to_thread``.
"""

from __future__ import annotations

import re
import warnings
from io import BytesIO

from lxml import etree
from PIL import Image, UnidentifiedImageError

from garimpo.erros import ArquivoInvalido, RespostaInvalida
from garimpo.formatos import Categoria, categoria_de
from garimpo.modelos import InfoArquivo

FORMATO_PILLOW: dict[str, str] = {
    "JPEG": "jpg",
    "MPO": "jpg",
    "PNG": "png",
    "WEBP": "webp",
    "GIF": "gif",
    "ICO": "ico",
    "BMP": "bmp",
    "AVIF": "avif",
    "TIFF": "tiff",
}

CONTENT_TYPES_GENERICOS = frozenset(
    {
        "",
        "application/octet-stream",
        "binary/octet-stream",
        "application/binary",
        "application/unknown",
    }
)

_INICIO_SVG = re.compile(
    rb"^\s*(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)*(?:<!DOCTYPE[^>]*>\s*)?<svg[\s>]", re.I | re.S
)
_MEDIDA = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(px)?\s*$")

_PARSER_XML = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    load_dtd=False,
    huge_tree=False,
    remove_comments=True,
)


def limitar_pixels(maximo: int) -> None:
    """Imagens maiores que isso são recusadas antes de decodificar (uma de 90 MP usa 350 MB)."""
    Image.MAX_IMAGE_PIXELS = maximo


def validar_content_type(content_type: str) -> None:
    """Aceita ``image/*`` e tipos genéricos (o conteúdo é conferido depois)."""
    if content_type.startswith("image/") or content_type in CONTENT_TYPES_GENERICOS:
        return
    raise RespostaInvalida(f"content-type não é imagem: {content_type}")


def validar_imagem(dados: bytes) -> InfoArquivo:
    """Decodifica o arquivo e devolve formato e dimensões reais."""
    if not dados:
        raise ArquivoInvalido("arquivo vazio")
    if _parece_svg(dados):
        return _validar_svg(dados)
    return _validar_raster(dados)


_ASSINATURAS: tuple[tuple[int, bytes, str], ...] = (
    (0, b"%PDF-", "pdf"),
    (0, b"\x1a\x45\xdf\xa3", "webm"),
    (0, b"#EXTM3U", "m3u8"),
    (0, b"ID3", "mp3"),
    (0, b"fLaC", "flac"),
    (0, b"OggS", "ogg"),
    (8, b"WAVE", "wav"),
    (8, b"AVI ", "avi"),
    (0, b"{\\rtf", "rtf"),
    (0, b"Rar!", "rar"),
    (0, b"7z\xbc\xaf\x27\x1c", "7z"),
    (0, b"\x1f\x8b", "gz"),
    (0, b"\xd0\xcf\x11\xe0", "doc"),
    (0, b"PK\x03\x04", "zip"),
    (4, b"ftyp", "mp4"),
    (0, b"\x47", "ts"),
)
# Formatos que dividem o mesmo contêiner: a assinatura não separa um do outro.
_FAMILIAS: tuple[frozenset[str], ...] = (
    frozenset({"webm", "mkv"}),
    frozenset({"ogg", "ogv", "opus"}),
    frozenset({"mp4", "mov", "m4a"}),
    frozenset({"doc", "xls", "ppt"}),
    frozenset({"zip", "docx", "xlsx", "pptx", "odt", "ods", "odp", "epub"}),
)
_SEM_ASSINATURA = frozenset({"csv", "txt", "json"})
_INICIO_HTML = re.compile(
    rb"^\s*(?:<!--.*?-->\s*)*<(?:!doctype html|html|head|body)\b", re.I | re.S
)


def identificar_arquivo(inicio: bytes, esperado: str) -> InfoArquivo:
    """Confere os primeiros bytes de um arquivo que não é imagem e devolve o formato real."""
    if not inicio:
        raise ArquivoInvalido("arquivo vazio")
    if _INICIO_HTML.match(inicio.removeprefix(b"\xef\xbb\xbf")):
        raise ArquivoInvalido("o servidor devolveu uma página, não o arquivo")
    if esperado in _SEM_ASSINATURA:
        return InfoArquivo(esperado)
    detectado = _detectar(inicio)
    if detectado is None:
        # MP3 sem ID3, AAC e MOV antigo não têm assinatura confiável: vale o que o site disse.
        if categoria_de(esperado) in (Categoria.AUDIO, Categoria.VIDEO):
            return InfoArquivo(esperado)
        raise ArquivoInvalido(f"o conteúdo não parece um .{esperado}")
    mesma_familia = any({detectado, esperado} <= familia for familia in _FAMILIAS)
    return InfoArquivo(esperado if mesma_familia else detectado)


def _detectar(inicio: bytes) -> str | None:
    return next(
        (f for posicao, marca, f in _ASSINATURAS if inicio.startswith(marca, posicao)), None
    )


def ler_dimensoes_parciais(dados: bytes) -> InfoArquivo | None:
    """Lê formato e tamanho só do cabeçalho (usado na sondagem com Range)."""
    if _parece_svg(dados):
        try:
            return _validar_svg(dados)
        except ArquivoInvalido:
            return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(BytesIO(dados)) as imagem:
                formato = FORMATO_PILLOW.get(imagem.format or "", (imagem.format or "").lower())
                largura, altura = imagem.size
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None
    return InfoArquivo(formato=formato, largura=largura, altura=altura)


def _validar_raster(dados: bytes) -> InfoArquivo:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(dados)) as imagem:
                imagem.verify()  # checa estrutura/CRC sem decodificar
            with Image.open(BytesIO(dados)) as imagem:
                formato_pillow = imagem.format or ""
                largura, altura = imagem.size
                if formato_pillow == "JPEG":
                    # decodifica em 1/8 da escala: percorre o arquivo todo, custa bem menos
                    imagem.draft("RGB", (max(1, largura // 8), max(1, altura // 8)))
                imagem.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ArquivoInvalido("imagem grande demais (possível bomba de descompressão)") from exc
    except UnidentifiedImageError as exc:
        raise ArquivoInvalido("conteúdo não é uma imagem reconhecida") from exc
    except (OSError, SyntaxError, ValueError, EOFError) as exc:
        raise ArquivoInvalido(f"imagem corrompida: {exc}") from exc

    formato = FORMATO_PILLOW.get(formato_pillow)
    if formato is None:
        raise ArquivoInvalido(f"formato não suportado: {formato_pillow or 'desconhecido'}")
    return InfoArquivo(formato=formato, largura=largura, altura=altura)


def _parece_svg(dados: bytes) -> bool:
    inicio = dados[:4096].lstrip(b"\xef\xbb\xbf")
    return bool(_INICIO_SVG.match(inicio))


def _validar_svg(dados: bytes) -> InfoArquivo:
    try:
        raiz = etree.fromstring(dados, parser=_PARSER_XML)
    except etree.XMLSyntaxError as exc:
        raise ArquivoInvalido(f"SVG malformado: {exc}") from exc
    if raiz is None or etree.QName(raiz).localname != "svg":
        raise ArquivoInvalido("XML não tem <svg> como raiz")

    largura = _medida(raiz.get("width"))
    altura = _medida(raiz.get("height"))
    if (largura is None or altura is None) and raiz.get("viewBox"):
        partes = raiz.get("viewBox").replace(",", " ").split()
        if len(partes) == 4:
            try:
                largura = largura or round(float(partes[2]))
                altura = altura or round(float(partes[3]))
            except ValueError:
                pass
    return InfoArquivo(formato="svg", largura=largura, altura=altura)


def _medida(valor: str | None) -> int | None:
    if not valor:
        return None
    match = _MEDIDA.match(valor)
    return round(float(match.group(1))) if match else None
