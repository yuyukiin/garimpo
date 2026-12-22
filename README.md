# Garimpo

[![testes](https://github.com/yuyukiin/garimpo/actions/workflows/testes.yml/badge.svg)](https://github.com/yuyukiin/garimpo/actions/workflows/testes.yml)

Cole o link de uma página, marque as mídias e baixe um `.zip`, na qualidade que escolher.

![Tela inicial: um geodo de ametista em 3D com o nome Garimpo escrito em cristal dourado](docs/prints/inicio.jpg)

## Vídeos no computador

Na [interface web](https://yuyukiin.github.io/garimpo/), cole o link de um vídeo público do YouTube (incluindo Shorts e youtu.be) ou Vimeo. Escolha a resolução e clique em **Baixar MP4**. Para vídeos em páginas comuns, o seletor aparece no cartão quando há várias versões. Esses arquivos entram no ZIP.

A prévia usa o player oficial. A consulta de formatos usa yt-dlp e mostra as resoluções encontradas com áudio, inclusive o tamanho quando conhecido. O FFmpeg fornecido por imageio-ffmpeg junta as faixas locais sem recodificar. A qualidade de reprodução do player é independente da escolhida para baixar.

**Windows x64** · [Baixar Garimpo portátil](https://yuyukiin.github.io/garimpo/Garimpo-Windows.zip). Extraia a pasta inteira e abra `Abrir Garimpo.cmd`. O aplicativo abre em [127.0.0.1:8764](http://127.0.0.1:8764) e escuta apenas no próprio PC. A pasta inclui Python, Node.js, FFmpeg e as dependências. Feche a janela do terminal para sair.

O servidor compartilhado limita cada mídia a 50 MiB na configuração do Render. Uma plataforma pode restringir consultas (HTTP 429), exigir login ou recusar o download mesmo depois de listar os formatos. Para arquivos maiores, use o portátil ou rode o projeto pelo código-fonte. No Windows com Python 3.11+ e Node.js 22+ no PATH, use o PowerShell em uma pasta vazia.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade https://github.com/yuyukiin/garimpo/archive/refs/heads/main.zip
.\.venv\Scripts\garimpo.exe web
```

Abra [127.0.0.1:8000](http://127.0.0.1:8000) e cole o mesmo link. O modo local também depende da disponibilidade na plataforma. Use apenas para conteúdo próprio ou autorizado. Os comandos de varredura de HTML continuam separados da consulta de plataformas.

## O problema

Baixar as mídias de uma página uma por uma é lento e costuma dar resultado ruim. O "salvar imagem como" pega a versão pequena, porque a grande está escondida no `srcset`. Imagem com carregamento tardio nem aparece no `src`. No fim sobra uma pasta com `image(3).webp`, arquivos repetidos e nenhum registro de onde cada um veio.

O Garimpo trata isso como um pipeline de dados: extrai, normaliza, tira os repetidos, valida e entrega uma saída que dá para auditar.

![Itens encontrados: cada documento, áudio ou arquivo ganha um cristal próprio](docs/prints/resultado.jpg)

| Escolher a versão de um item | No celular |
|---|---|
| ![Visor com um vídeo e as opções 720p e 360p](docs/prints/visor.jpg) | ![Tela inicial e resultados no celular](docs/prints/celular.jpg) |

## O que ele encontra

| Tipo | De onde sai | Escolha de qualidade |
|---|---|---|
| Imagens | `img`, `srcset`, `picture`, lazy-load, CSS inline, `og:image`, ícones, dados embutidos em `<script>`, link em volta da miniatura | todas as versões da página |
| Vídeos | `video`, `source`, links, `og:video`, JSON-LD, playlists HLS (`.m3u8`) | sim, quando o site oferece mais de uma |
| Áudios | `audio`, links, `og:audio`, JSON-LD | sim, quando há mais de uma fonte |
| Documentos | links e conteúdo embutido: PDF, Word, Excel, PowerPoint, OpenDocument, EPUB, CSV, TXT, JSON | |
| Outros arquivos | links para ZIP, RAR, 7z e GZ | |

O link também pode ser direto para um arquivo.

## Como funciona

```mermaid
flowchart LR
    A[link] --> B{rede segura<br/>+ robots.txt}
    B --> C[lê o HTML]
    C --> D[encontra as mídias]
    D --> E[junta as versões<br/>do mesmo item]
    E --> F[você escolhe]
    F --> G[baixa em paralelo]
    G --> H[confere o conteúdo<br/>e tira repetidos]
    H --> I[.zip + manifest]
```

O `manifest.csv` (e o `.json`) lista **toda** URL considerada, inclusive as que não entraram, com motivo, tamanho, SHA-256, medidas, tipo e horário. Dá para carregar direto num banco ou num DataFrame.

## Como rodar

Precisa do Python 3.11 ou mais novo. No Windows (PowerShell):

```powershell
git clone https://github.com/yuyukiin/garimpo.git
cd garimpo
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install .
garimpo web
```

Depois abra http://127.0.0.1:8000. No Linux e no macOS, troque as linhas do venv por `python3 -m venv .venv` e `source .venv/bin/activate`.

### Pelo terminal

```powershell
garimpo scan https://exemplo.com                          # só lista
garimpo baixar https://exemplo.com --so documento,video   # só esses tipos
garimpo baixar https://exemplo.com --min-largura 500 --qualidade max --saida .\fotos
garimpo baixar https://exemplo.com --tipos webp,png --sem-zip
```

`garimpo baixar --help` mostra todas as opções.

### Galeria de exemplo

Uma página gerada por código, com todos os casos que o Garimpo trata, inclusive os que dão errado:

```powershell
pip install -e ".[dev]"
python exemplos\gerar_demo.py
python -m http.server 8765 --directory exemplos\demo
garimpo web --permitir-rede-local     # em outro terminal; cole http://127.0.0.1:8765/
```

### Testes

```powershell
pytest
ruff check .
mypy
```

Nenhum teste usa a internet: há uma web falsa em memória e um servidor local para o teste de ponta a ponta.

## Decisões técnicas

- **O núcleo não conhece as interfaces.** `nucleo/` e `rede/` não importam FastAPI nem Typer. A API e o terminal chamam os mesmos três casos de uso em `nucleo/servico.py`.
- **Proteção contra SSRF na conexão.** O host é resolvido uma vez, só passa se o IP for público, e o socket abre nesse mesmo IP. Cada redirecionamento é validado de novo. Vale para a varredura de páginas e a transferência dos arquivos, inclusive segmentos de vídeo. A leitura de metadados por yt-dlp tem transporte próprio e recebe somente URLs canônicas de vídeos individuais dos dois provedores.
- **Arquivo grande não passa pela memória.** Vídeo, áudio e documento vão direto para o disco. Imagem fica em memória porque precisa ser decodificada.
- **O conteúdo manda, não o `content-type`.** O Pillow abre cada imagem, o SVG passa por um parser XML sem rede nem entidades, e o resto é conferido pela assinatura nos primeiros bytes. Página de login salva como `.pdf` vira erro no manifest.
- **HLS sem ffmpeg.** O Garimpo lê a playlist, mostra as qualidades e junta os segmentos num arquivo só.
- **Agrupamento com union-find.** Elementos com a mesma URL, ou com nomes que só mudam no tamanho (`foto-300x200.jpg` e `foto.jpg`), viram um item com várias versões.
- **Resultado sempre igual.** Os downloads terminam fora de ordem, mas são gravados na ordem da página. Entre dois arquivos iguais, o que aparece primeiro é sempre o que fica.
- **Interface sem framework e sem build.** São módulos ES nativos. O geodo usa Three.js e shaders próprios para simular a refração nos prismas de quartzo e os reflexos nas facetas. A cena ajusta a resolução, para ao exibir resultados e usa uma imagem de reserva sem WebGL.

## Limitações

- Lê o HTML que o servidor entrega, inclusive os dados embutidos em `<script>`, mas não executa JavaScript. O que o site só busca depois de abrir não aparece.
- Site que bloqueia robôs ou exige login responde com erro, e o Garimpo mostra qual foi.
- A consulta de plataformas trata vídeos individuais com MP4 público no YouTube e Vimeo. Não usa cookies de login e não baixa playlists inteiras, streams protegidos, transmissões ao vivo ou Spotify.
- Vídeo HLS com o áudio num arquivo separado ainda não é suportado.
- Dizer que duas imagens são a mesma é uma heurística baseada no nome, e pode errar.
- O tamanho mostrado antes de baixar é uma estimativa no caso das imagens.

Use em páginas suas ou que você tem autorização para copiar. O `robots.txt` é respeitado por padrão, e o direito autoral do que você baixa continua sendo do autor.

## Colocar no ar

A página pública fica no GitHub Pages e chama o motor, que roda no plano gratuito do [Render](https://render.com). O servidor dorme depois de 15 minutos parado, e a primeira busca espera ele acordar. A galeria de exemplo não depende dele.

1. **Motor:** [criar no Render](https://render.com/deploy?repo=https://github.com/yuyukiin/garimpo). O `render.yaml` sobe também o [Sentinela](https://github.com/yuyukiin/sentinela), que divide a mesma franquia. Há um `Dockerfile` para outras hospedagens.
2. **Página:** o workflow `pagina` roda `python exemplos/montar_pagina.py pasta https://endereco-do-motor/` e publica a cada push na `main`.

Um servidor aberto que busca o link de qualquer pessoa precisa de limites. O modo público (`GARIMPO_PUBLICO=1`) liga estes:

- conecta só no IP que acabou de ser aprovado, o que barra rede interna, metadados de nuvem e troca de DNS no meio do caminho;
- só portas 80 e 443, e `robots.txt` sempre respeitado;
- pedidos por minuto por IP, buscas e downloads ao mesmo tempo, tamanho por arquivo e cota de bytes por dia;
- CORS só para as origens em `GARIMPO_ORIGENS_PERMITIDAS`.

Todos são campos de [`config.py`](src/garimpo/config.py) e aceitam variável de ambiente com o prefixo `GARIMPO_`.

## Próximos passos

- [ ] Gravar os manifests num PostgreSQL, com consultas de exemplo.
- [ ] Modo opcional com navegador, para páginas que dependem de JavaScript.
- [ ] Juntar vídeo e áudio separados do HLS.
- [ ] Cancelar um download em andamento.

Para entender o código, comece pelo [guia de leitura](docs/GUIA-DE-LEITURA.md).

## Licença

[MIT](LICENSE). O Three.js também é MIT, e a fonte Familjen Grotesk usa a [SIL OFL](src/garimpo/interfaces/web/fontes/OFL.txt).
