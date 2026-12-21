"""Catálogo de formatos: extensões, content-types e categoria de cada um.

É a única fonte dessa informação. Extrator, filtros, validação e interfaces consultam aqui.
"""

from __future__ import annotations

from enum import StrEnum


class Categoria(StrEnum):
    IMAGEM = "imagem"
    VIDEO = "video"
    AUDIO = "audio"
    DOCUMENTO = "documento"
    ARQUIVO = "arquivo"


# formato: (extensões extras, content-types)
_Formatos = dict[str, tuple[tuple[str, ...], tuple[str, ...]]]

_IMAGENS: _Formatos = {
    "jpg": (("jpeg", "jpe", "jfif", "pjpeg"), ("image/jpeg", "image/jpg", "image/pjpeg")),
    "png": (("apng",), ("image/png", "image/apng")),
    "webp": ((), ("image/webp",)),
    "gif": ((), ("image/gif",)),
    "svg": (("svgz",), ("image/svg+xml",)),
    "avif": ((), ("image/avif",)),
    "ico": (("cur",), ("image/x-icon", "image/vnd.microsoft.icon")),
    "bmp": ((), ("image/bmp",)),
    "tiff": (("tif",), ("image/tiff",)),
}
_VIDEOS: _Formatos = {
    "mp4": (("m4v",), ("video/mp4", "video/x-m4v")),
    "webm": ((), ("video/webm",)),
    "mov": ((), ("video/quicktime",)),
    "ogv": ((), ("video/ogg",)),
    "mkv": ((), ("video/x-matroska",)),
    "avi": ((), ("video/x-msvideo",)),
    "ts": ((), ("video/mp2t",)),
    "m3u8": ((), ("application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl")),
}
_AUDIOS: _Formatos = {
    "mp3": ((), ("audio/mpeg", "audio/mp3")),
    "m4a": (("m4b",), ("audio/mp4", "audio/x-m4a")),
    "ogg": (("oga",), ("audio/ogg", "application/ogg")),
    "opus": ((), ("audio/opus",)),
    "wav": ((), ("audio/wav", "audio/x-wav", "audio/wave")),
    "flac": ((), ("audio/flac", "audio/x-flac")),
    "aac": ((), ("audio/aac",)),
}
_OOXML = "application/vnd.openxmlformats-officedocument"
_ODF = "application/vnd.oasis.opendocument"
_DOCUMENTOS: _Formatos = {
    "pdf": ((), ("application/pdf", "application/x-pdf")),
    "doc": ((), ("application/msword",)),
    "docx": ((), (f"{_OOXML}.wordprocessingml.document",)),
    "xls": ((), ("application/vnd.ms-excel",)),
    "xlsx": (("xlsm",), (f"{_OOXML}.spreadsheetml.sheet",)),
    "ppt": ((), ("application/vnd.ms-powerpoint",)),
    "pptx": ((), (f"{_OOXML}.presentationml.presentation",)),
    "odt": ((), (f"{_ODF}.text",)),
    "ods": ((), (f"{_ODF}.spreadsheet",)),
    "odp": ((), (f"{_ODF}.presentation",)),
    "epub": ((), ("application/epub+zip",)),
    "rtf": ((), ("application/rtf", "text/rtf")),
    "csv": ((), ("text/csv",)),
    "txt": ((), ()),
    "json": (("geojson",), ("application/geo+json",)),
}
_ARQUIVOS: _Formatos = {
    "zip": ((), ("application/zip", "application/x-zip-compressed")),
    "rar": ((), ("application/vnd.rar", "application/x-rar-compressed")),
    "7z": ((), ("application/x-7z-compressed",)),
    "gz": (("tgz",), ("application/gzip", "application/x-gzip")),
}

_CATALOGO: dict[Categoria, _Formatos] = {
    Categoria.IMAGEM: _IMAGENS,
    Categoria.VIDEO: _VIDEOS,
    Categoria.AUDIO: _AUDIOS,
    Categoria.DOCUMENTO: _DOCUMENTOS,
    Categoria.ARQUIVO: _ARQUIVOS,
}

CATEGORIA_POR_FORMATO: dict[str, Categoria] = {
    formato: categoria for categoria, formatos in _CATALOGO.items() for formato in formatos
}
EXTENSAO_PARA_FORMATO: dict[str, str] = {
    extensao: formato
    for formatos in _CATALOGO.values()
    for formato, (extras, _) in formatos.items()
    for extensao in (formato, *extras)
}
MIME_PARA_FORMATO: dict[str, str] = {
    mime: formato
    for formatos in _CATALOGO.values()
    for formato, (_, mimes) in formatos.items()
    for mime in mimes
}
FORMATOS_SUPORTADOS: tuple[str, ...] = tuple(CATEGORIA_POR_FORMATO)

COMPRIMIVEIS = frozenset(
    {"svg", "bmp", "ico", "tiff", "wav", "doc", "xls", "ppt", "rtf", "csv", "txt", "json"}
)
"""Formatos em que o deflate compensa. Os outros já são comprimidos e só gastariam CPU."""


def categoria_de(formato: str | None) -> Categoria:
    """Formato desconhecido conta como imagem: só tags de imagem geram item sem formato."""
    return CATEGORIA_POR_FORMATO.get(formato or "", Categoria.IMAGEM)
