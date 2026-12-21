# Guia de leitura do Garimpo

Pra entender o código sem se perder: primeiro a ideia, depois a ordem de leitura, depois os dois caminhos que tudo percorre (varrer e baixar). Os números de linha são aproximados; se mudarem, procure pelo nome da função.

## 1. A ideia em uma frase

O Garimpo é um **pipeline de três etapas**: **extrair** (HTML → lista de mídias), **escolher** (qualidade e filtros) e **carregar** (baixar, validar, deduplicar, empacotar com manifest). É um ETL pequeno, e é assim que vale contar no portfólio.

```
URL ──► rede/ (busca segura) ──► nucleo/extrator ──► ItemMidia[] ──► nucleo/qualidade
                                                                         │
 .zip + manifest ◄── nucleo/empacotador ◄── nucleo/downloader ◄── Alvo[] ┘
```

A regra de ouro da arquitetura: **o núcleo não sabe que existe web, CLI ou FastAPI**. As interfaces (`api.py`, `cli.py`) só chamam `nucleo/servico.py`. Por isso dá pra testar tudo sem navegador e sem internet.

## 2. Ordem de leitura (uns 90 minutos)

| # | Arquivo | Por que ler agora |
|---|---|---|
| 1 | `modelos.py` | Os substantivos do projeto: `Variante`, `ItemMidia`, `Alvo`, `Baixado`, `Resumo`, `Status`. Sem isso o resto não faz sentido. |
| 2 | `config.py` | Todos os limites e políticas num só lugar. Imutável (`frozen`), com `.com(...)` pra criar cópias. |
| 3 | `erros.py` | A hierarquia de exceções. Cada erro vira um status HTTP em `api.py` (`STATUS_POR_ERRO`). |
| 4 | `nucleo/servico.py` | **O mapa do projeto.** Três casos de uso: `varrer`, `baixar`, `garimpar`. |
| 5 | `nucleo/extrator.py` | A parte mais "inteligente": do HTML às variantes agrupadas. |
| 6 | `formatos.py` e `nucleo/qualidade.py` | O catálogo de formatos por categoria, e a escolha max/média/mín com filtros. |
| 7 | `rede/` (`seguranca`, `cliente`, `robots`) | Segurança: SSRF, redirects, retry, limite de bytes, robots.txt. |
| 8 | `nucleo/downloader.py` e `empacotador.py` | Download concorrente, validação, dedup por hash, zip + manifest. |
| 9 | `interfaces/` | Casca fina sobre o núcleo. Por último, de propósito. |

## 3. Os modelos (leia isso primeiro)

- **`Variante`**: *uma URL* de uma mídia, com o que se sabe dela (largura, altura, formato, origem, bytes).
- **`ItemMidia`**: *uma mídia* da página (foto, vídeo, PDF...), com 1 ou mais variantes (as "qualidades"). Um `<img srcset>` com 3 tamanhos é **1 item com 3 variantes**.
- **`Alvo`**: o que a pessoa decidiu baixar (uma URL escolhida).
- **`Baixado`**: o resultado de baixar um alvo (com `Status`: baixado, duplicada, filtrada, erro, bloqueada por robots…).
- **`Resumo`**: os totais que aparecem no fim e no manifest.

Pensa assim: **extração produz `ItemMidia`; escolha produz `Alvo`; download produz `Baixado`.**

## 4. Caminho 1 — varrer uma página (`servico.varrer`)

1. `normalizar_url_entrada` (`nucleo/urls.py`) aceita `exemplo.com` e vira `https://exemplo.com/`.
2. `ClienteSeguro` abre a conexão. Antes de qualquer GET, `GuardaRede.validar` resolve o DNS e **recusa IP privado/loopback** (proteção SSRF).
3. `VerificadorRobots` consulta o robots.txt do site. Se proibir, levanta `BloqueadoPorRobots`.
4. O HTML é lido com limite de bytes. Se o link já for um arquivo (um PDF, por exemplo), ele vira o único item.
5. `extrair_midias` (`extrator.py`) faz o trabalho pesado:
   - `_coletar_grupos` junta tudo que é mídia: `<video>`, `<audio>`, links para PDF e outros documentos, JSON-LD, `<img>`, `srcset`, `<picture><source>`, atributos de lazy-load (`data-src`, `data-srcset`…), `og:image`, `twitter:image`, favicon/apple-touch-icon, `<video poster>`, `background-image` inline.
   - `srcset.py` interpreta o `srcset` pela regra do WHATWG (URLs podem ter vírgula).
   - `_consolidar` agrupa grupos que são **a mesma imagem** usando **union-find** (`_UniaoBusca`): une por URL idêntica e por `chave_de_agrupamento` (para imagem e vídeo, a URL sem sufixos de tamanho tipo `-400x225` e sem parâmetros). É uma heurística, por isso está nas limitações do README.
   - `_completar_pela_proporcao` deduz a altura que falta usando a proporção que o item já conhece.
6. Opcional (`--sondar`): `sondagem.py` faz uma requisição com `Range` pra ler só o começo da imagem e descobrir as dimensões reais.
7. `conferir_arquivos` pergunta o tamanho de vídeos e documentos com um `Range` de 1 byte, e `hls.py` abre as playlists `.m3u8` para listar as qualidades.
8. Sai um `ResultadoVarredura` com os itens.

## 5. Caminho 2 — escolher qualidade (`qualidade.py`)

- `Qualidade.MAX` = a última variante, `MIN` = a primeira, `MEDIA` = a de índice `(n-1)/2`. As variantes já vêm ordenadas por tamanho.
- `Filtro` guarda largura/altura mínimas e tipos aceitos. **Medida desconhecida passa** no pré-filtro (não dá pra reprovar o que não se sabe) e é **reavaliada depois do download**, com as medidas reais.
- `selecionar_alvos` aplica a qualidade global a todos os itens; na web, cada imagem pode ter a sua (a interface monta os `Alvo` direto).

## 6. Caminho 3 — baixar (`servico._baixar` → `Downloader` → `Empacotador`)

1. `servico._baixar` remove URLs repetidas e separa os que o filtro já reprovou (eles vão pro manifest como "filtrada", não somem).
2. `Downloader` baixa **vários ao mesmo tempo** (`asyncio` + semáforo de `config.concorrencia`). Cada um passa por: checagem SSRF, robots, GET com limite de bytes, **validação do conteúdo** (`validacao.py`: Pillow abre a imagem de verdade; SVG é lido com lxml sem entidades nem rede) e reavaliação do filtro. Imagem passa pela memória; vídeo, áudio e documento vão direto para o disco e são conferidos pelos primeiros bytes.
3. **Detalhe importante:** os downloads terminam fora de ordem, mas o resultado é gravado **na ordem da página** através de um *reorder buffer* em `servico._baixar`. Isso deixa a deduplicação por SHA-256 **determinística**: se duas URLs têm a mesma imagem, sempre a primeira da página vence. Houve um teste instável por causa disso.
4. `Empacotador` grava o `.zip` (`ZIP_STORED`, porque JPEG/PNG/WebP já são comprimidos) com os arquivos de nome sanitizado (`nomes.py`), mais `manifest.json` e `manifest.csv`.

## 7. Segurança (`rede/`), o que mais impressiona em entrevista

Três camadas contra SSRF:

1. **Antes de conectar:** `GuardaRede.validar` resolve o host e exige que **todos** os IPs sejam públicos (`ipaddress.is_global`; IPv6 mapeado e 6to4/Teredo são "desembrulhados").
2. **A cada redirect:** o `ClienteSeguro` segue redirects **manualmente** e valida cada salto (um site público poderia redirecionar pra `127.0.0.1`).
3. **Depois de conectar:** `verificar_ip_conectado` confere o IP do socket de verdade (reduz a janela de DNS rebinding; fica desligada se houver proxy no ambiente).

Também: robots.txt pela RFC 9309 (resposta 4xx = liberado, 5xx ou falha de rede = proibido, por segurança), cache por origem com lock, retry com backoff respeitando `Retry-After`, limite de bytes por página/imagem/total, user-agent identificado.

## 8. Interfaces

- **`api.py` (FastAPI):** `criar_app(config)` monta tudo. Endpoints: `/api/varrer`, `/api/downloads` (cria job, responde 202), `/api/downloads/{id}` (progresso), `/zip`, `/manifest.json|csv`, `/api/saude`. `_politica` aplica as regras do **modo público**: robots obrigatório, rede local proibida, lista de domínios, limite por IP (`limite.py`) e token opcional.
- **`jobs.py`:** downloads em segundo plano na memória; o front consulta o progresso por polling. Expiram em 30 min.
- **`cli.py` (Typer + Rich):** `scan`, `baixar`, `web`. Nada de regra de negócio aqui.
- **`web/`:** HTML + CSS + módulos ES, sem framework. `estado.js` guarda o estado, `grade.js` a grade masonry, `visor.js` o item em tela cheia, `barras.js` filtros e seleção, `download.js` o progresso. A abertura em 3D fica em `cena/` (geometria e shaders) e `palco.js` a liga à página.

## 9. Testes (`tests/`)

- `conftest.py` tem a **`WebFalsa`**: uma "mini-internet" em memória (`httpx.MockTransport` + DNS falso). Por isso nenhum teste usa rede.
- `test_e2e_local.py` sobe um `http.server` de verdade e roda o pipeline inteiro.
- Pra entender uma regra, **leia o teste dela antes do código**: os nomes dos testes descrevem o comportamento.
- Rodar tudo: `pytest`. Cobertura: `pytest --cov=garimpo`.

## 10. Experimentos pra fixar (30 min)

1. `garimpo scan http://127.0.0.1:8765/ --permitir-rede-local` com a demo rodando (`python exemplos/gerar_demo.py`, depois `python -m http.server 8765 --directory exemplos/demo`). Compare a saída com o HTML da demo.
2. Coloque um `print` em `_consolidar` e veja quais grupos viram o mesmo item.
3. Mude `Qualidade.MEDIA` pra outra fórmula e rode `pytest tests/test_qualidade.py` pra ver o que quebra.
4. Tente `garimpo scan http://localhost/` e siga o erro até `GuardaRede.validar`.
5. Rode `GARIMPO_PUBLICO=1 uvicorn garimpo.interfaces.api:criar_app --factory` e dispare `/api/varrer` 25 vezes pra ver o `429`.

## 11. Perguntas que um entrevistador faria (e onde está a resposta)

| Pergunta | Onde olhar |
|---|---|
| Como você evita SSRF? | `rede/seguranca.py`, `rede/cliente.py` (redirect manual) |
| Por que a deduplicação é determinística? | `servico._baixar` (reorder buffer) |
| Por que não usou Playwright/Selenium? | README, "Limitações": lê só o HTML, deliberado e documentado |
| Por que sem framework no front? | README, "Decisões técnicas" |
| Como testou sem internet? | `tests/conftest.py` (`WebFalsa`) |
| O que muda ao expor na internet? | `api._politica`, `interfaces/limite.py`, seção "Publicar na web" |
| Onde um PostgreSQL entraria? | Em `servico`, depois de `Empacotador`: gravar `ResultadoVarredura` e `Baixado` em tabelas (próximo passo do README) |
