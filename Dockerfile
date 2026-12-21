# Garimpo — imagem para hospedar a interface web (modo público opcional).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install .

# não roda como root
RUN useradd --create-home --uid 10001 garimpo
USER garimpo

# modo público por padrão na imagem; sobrescreva com -e GARIMPO_PUBLICO=0 para uso privado
ENV GARIMPO_PUBLICO=1 \
    GARIMPO_MAX_ITENS=100 \
    GARIMPO_MAX_BYTES_TOTAL=104857600 \
    GARIMPO_MAX_BYTES_MIDIA=62914560 \
    GARIMPO_CONCORRENCIA=4

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import os,urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/saude', timeout=3)"

# sem --proxy-headers de propósito: o IP do cliente vem de GARIMPO_CABECALHO_IP (veja o README)
CMD ["sh", "-c", "exec uvicorn garimpo.interfaces.api:criar_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
