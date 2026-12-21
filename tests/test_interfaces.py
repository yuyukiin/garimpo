"""API (FastAPI TestClient) e CLI (Typer CliRunner), sempre sobre a web falsa."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from garimpo.interfaces import cli
from garimpo.interfaces.api import criar_app
from tests.conftest import WebFalsa, gerar_imagem

PAGINA = "https://galeria.exemplo/"
HTML = """<html><head><title>Galeria</title>
<meta property="og:image" content="/grande-1600x900.jpg"></head><body>
<img src="/grande-400x225.jpg" srcset="/grande-400x225.jpg 400w, /grande-1600x900.jpg 1600w" alt="Grande">
<img src="/pixel.gif" width="1" height="1">
<img src="/sem-medida.png" alt="sem medida">
</body></html>"""


@pytest.fixture
def web_site(web: WebFalsa) -> WebFalsa:
    web.html(PAGINA, HTML)
    web.imagem(f"{PAGINA}grande-400x225.jpg", gerar_imagem("JPEG", 400, 225), "image/jpeg")
    web.imagem(f"{PAGINA}grande-1600x900.jpg", gerar_imagem("JPEG", 1600, 900), "image/jpeg")
    web.imagem(f"{PAGINA}pixel.gif", gerar_imagem("GIF", 1, 1), "image/gif")
    web.imagem(f"{PAGINA}sem-medida.png", gerar_imagem("PNG", 50, 50), "image/png")
    web.responder(f"{PAGINA}robots.txt", httpx.Response(200, text="User-agent: *\nAllow: /\n"))
    return web


# ------------------------------------------------------------------ API


@pytest.fixture
def cliente_api(web_site: WebFalsa) -> TestClient:
    return TestClient(criar_app(web_site.config()))


def test_pagina_inicial_com_csp(cliente_api: TestClient) -> None:
    resposta = cliente_api.get("/")
    assert resposta.status_code == 200
    assert "Garimpo" in resposta.text
    assert "script-src 'self'" in resposta.headers["content-security-policy"]
    assert cliente_api.get("/static/js/main.js").status_code == 200
    assert cliente_api.get("/static/css/app.css").status_code == 200
    assert cliente_api.get("/favicon.ico").headers["content-type"] == "image/x-icon"
    assert cliente_api.get("/api/saude").json()["status"] == "ok"


def test_api_varrer(cliente_api: TestClient) -> None:
    resposta = cliente_api.post("/api/varrer", json={"url": "galeria.exemplo/"})
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["titulo"] == "Galeria"
    assert corpo["total_itens"] == 3
    grande = corpo["itens"][0]
    assert grande["alt"] == "Grande"
    assert [v["largura"] for v in grande["variantes"]] == [400, 1600]
    assert set(grande["origens"]) == {"img", "srcset", "og"}


def test_api_varrer_com_sondagem_mede_imagem_sem_tamanho(cliente_api: TestClient) -> None:
    corpo = cliente_api.post("/api/varrer", json={"url": PAGINA, "sondar": True}).json()
    sem_medida = next(i for i in corpo["itens"] if i["alt"] == "sem medida")
    assert (sem_medida["variantes"][0]["largura"], sem_medida["variantes"][0]["altura"]) == (50, 50)


def test_api_baixar_devolve_zip_com_resumo(cliente_api: TestClient) -> None:
    corpo = {
        "pagina": PAGINA,
        "arquivos": [
            {
                "url": f"{PAGINA}grande-1600x900.jpg",
                "item_id": "x",
                "origem": "srcset",
                "alt": "Grande",
            },
            {"url": f"{PAGINA}pixel.gif"},
        ],
        "min_largura": 10,
        "qualidade": "max",
    }
    resposta = cliente_api.post("/api/baixar", json=corpo)
    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["content-type"] == "application/zip"
    assert "garimpo-galeria.exemplo-" in resposta.headers["content-disposition"]
    resumo = json.loads(resposta.headers["x-garimpo-resumo"])
    assert (resumo["ok"], resumo["filtradas"]) == (1, 1)
    arquivo = zipfile.ZipFile(io.BytesIO(resposta.content))
    assert "001_grande-1600x900.jpg" in arquivo.namelist()
    manifest = json.loads(arquivo.read("manifest.json"))
    assert manifest["parametros"]["origem_requisicao"] == "web"


def test_api_download_em_segundo_plano(cliente_api: TestClient) -> None:
    corpo = {
        "pagina": PAGINA,
        "arquivos": [{"url": f"{PAGINA}grande-1600x900.jpg"}, {"url": f"{PAGINA}nao-existe.jpg"}],
    }
    with cliente_api:  # mantém o event loop vivo entre as requisições
        criado = cliente_api.post("/api/downloads", json=corpo)
        assert criado.status_code == 202
        job_id = criado.json()["id"]
        for _ in range(200):
            status = cliente_api.get(f"/api/downloads/{job_id}").json()
            if status["estado"] != "rodando":
                break
        assert status["estado"] == "concluido"
        assert (status["feitos"], status["total"]) == (2, 2)
        assert status["resumo"]["ok"] == 1 and status["resumo"]["erros"] == 1
        assert status["falhas"][0]["erro"] == "HTTP 404"

        arquivo = zipfile.ZipFile(
            io.BytesIO(cliente_api.get(f"/api/downloads/{job_id}/zip").content)
        )
        assert "001_grande-1600x900.jpg" in arquivo.namelist()
        manifest = cliente_api.get(f"/api/downloads/{job_id}/manifest.json").json()
        assert len(manifest["arquivos"]) == 2
        csv_texto = cliente_api.get(f"/api/downloads/{job_id}/manifest.csv").text
        assert csv_texto.startswith("indice,url,arquivo")
        assert cliente_api.get("/api/downloads/naoexiste").status_code == 404


@pytest.mark.parametrize(
    ("url", "status", "erro"),
    [
        ("http://127.0.0.1/", 400, "UrlBloqueada"),
        ("ftp://galeria.exemplo/", 400, "UrlInvalida"),
        ("https://galeria.exemplo/nao-existe", 422, "RespostaInvalida"),
    ],
)
def test_api_erros_viram_status_http(
    cliente_api: TestClient, url: str, status: int, erro: str
) -> None:
    resposta = cliente_api.post("/api/varrer", json={"url": url})
    assert resposta.status_code == status
    assert resposta.json()["erro"] == erro


def test_api_robots_bloqueia_pagina_e_flag_desliga(web_site: WebFalsa) -> None:
    web_site.responder(
        f"{PAGINA}robots.txt", httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    api = TestClient(criar_app(web_site.config()))
    assert api.post("/api/varrer", json={"url": PAGINA}).status_code == 403
    assert (
        api.post("/api/varrer", json={"url": PAGINA, "respeitar_robots": False}).status_code == 200
    )


def test_api_valida_entrada(cliente_api: TestClient) -> None:
    assert (
        cliente_api.post("/api/baixar", json={"pagina": PAGINA, "arquivos": []}).status_code == 422
    )
    resposta = cliente_api.post(
        "/api/baixar",
        json={"pagina": PAGINA, "arquivos": [{"url": f"{PAGINA}a.jpg"}], "tipos": ["exe"]},
    )
    assert resposta.status_code == 422
    assert "tipo desconhecido" in resposta.json()["detail"]


# ------------------------------------------------------------------ CLI


@pytest.fixture
def runner(web_site: WebFalsa, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    def criar_config_falsa(**kwargs: object) -> object:
        return web_site.config(respeitar_robots=not kwargs.get("ignorar_robots", False))

    monkeypatch.setattr(cli, "criar_config", criar_config_falsa)
    return CliRunner()


def test_cli_scan_tabela(runner: CliRunner) -> None:
    resultado = runner.invoke(cli.app, ["scan", PAGINA])
    assert resultado.exit_code == 0, resultado.output
    assert "Galeria" in resultado.output
    assert "1600×?" in resultado.output  # srcset 1600w só informa a largura
    assert "3 itens" in resultado.output


def test_cli_scan_json(runner: CliRunner) -> None:
    resultado = runner.invoke(cli.app, ["-s", "scan", PAGINA, "--json"])
    assert resultado.exit_code == 0, resultado.output
    dados = json.loads(resultado.stdout)
    assert dados["total_itens"] == 3
    assert dados["itens"][0]["variantes"][-1]["largura"] == 1600


def test_cli_baixar(runner: CliRunner, tmp_path: Path) -> None:
    resultado = runner.invoke(
        cli.app,
        ["baixar", PAGINA, "--qualidade", "min", "--min-largura", "10", "--saida", str(tmp_path)],
    )
    assert resultado.exit_code == 0, resultado.output
    (zip_gerado,) = tmp_path.glob("garimpo-galeria.exemplo-*.zip")
    nomes = zipfile.ZipFile(zip_gerado).namelist()
    # qualidade mín. pega a variante 400w; pixel 1x1 cai no pré-filtro
    assert "001_grande-400x225.jpg" in nomes
    assert not any("pixel" in n for n in nomes)
    assert "baixados" in resultado.output
    # ...mas o descarte fica registrado no manifest, sem ter baixado o arquivo
    manifest = json.loads(zipfile.ZipFile(zip_gerado).read("manifest.json"))
    pixel = next(r for r in manifest["arquivos"] if r["url"].endswith("pixel.gif"))
    assert pixel["status"] == "filtrada" and pixel["erro"].startswith("pré-filtro")
    assert manifest["resumo"]["filtradas"] == 1
    assert "arquivo_saida" not in manifest["resumo"]


def test_cli_tipo_invalido(runner: CliRunner, tmp_path: Path) -> None:
    resultado = runner.invoke(
        cli.app, ["baixar", PAGINA, "--tipos", "exe", "--saida", str(tmp_path)]
    )
    assert resultado.exit_code == 2
    assert "tipo desconhecido" in resultado.output


def test_cli_erro_de_dominio_vira_exit_1(runner: CliRunner) -> None:
    resultado = runner.invoke(cli.app, ["scan", "https://galeria.exemplo/nao-existe"])
    assert resultado.exit_code == 1
    assert "RespostaInvalida" in resultado.output


# ------------------------------------------------------------------ modo público


def _api_publica(web_site: WebFalsa, **mudancas: object) -> TestClient:
    return TestClient(criar_app(web_site.config(publico=True, **mudancas)))


def test_saude_informa_modo_publico(web_site: WebFalsa, cliente_api: TestClient) -> None:
    assert cliente_api.get("/api/saude").json()["publico"] is False
    assert _api_publica(web_site).get("/api/saude").json()["publico"] is True


def test_modo_publico_forca_robots_mesmo_se_o_cliente_pedir_para_ignorar(
    web_site: WebFalsa,
) -> None:
    web_site.responder(
        f"{PAGINA}robots.txt", httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    api = _api_publica(web_site)
    resposta = api.post("/api/varrer", json={"url": PAGINA, "respeitar_robots": False})
    assert resposta.status_code == 403
    assert resposta.json()["erro"] == "BloqueadoPorRobots"


def test_modo_publico_nao_libera_rede_local(web_site: WebFalsa) -> None:
    web_site.hosts_privados["interno.exemplo"] = "10.0.0.5"
    api = _api_publica(web_site, permitir_rede_local=True)
    resposta = api.post("/api/varrer", json={"url": "https://interno.exemplo/"})
    assert resposta.status_code == 400
    assert resposta.json()["erro"] == "UrlBloqueada"


def test_modo_publico_limita_requisicoes_por_ip(web_site: WebFalsa) -> None:
    api = _api_publica(web_site, limite_por_minuto=2)
    corpo = {"url": PAGINA}
    assert api.post("/api/varrer", json=corpo).status_code == 200
    assert api.post("/api/varrer", json=corpo).status_code == 200
    bloqueada = api.post("/api/varrer", json=corpo)
    assert bloqueada.status_code == 429
    assert bloqueada.json()["erro"] == "LimiteExcedido"
    assert int(bloqueada.headers["retry-after"]) >= 1


def test_modo_publico_lista_de_dominios(web_site: WebFalsa) -> None:
    api = _api_publica(web_site, dominios_permitidos="galeria.exemplo, Outro.Exemplo")
    assert api.post("/api/varrer", json={"url": PAGINA}).status_code == 200
    assert api.post("/api/varrer", json={"url": "https://www.galeria.exemplo/"}).status_code != 403
    negada = api.post("/api/varrer", json={"url": "https://naoliberado.exemplo/"})
    assert negada.status_code == 403
    assert negada.json()["erro"] == "DominioNaoPermitido"
    # sufixo parecido não pode passar: "fakegaleria.exemplo" não é subdomínio
    assert api.post("/api/varrer", json={"url": "https://fakegaleria.exemplo/"}).status_code == 403


def test_modo_publico_token_passa_pelas_restricoes(web_site: WebFalsa) -> None:
    api = _api_publica(
        web_site, dominios_permitidos="so-este.exemplo", token="segredo", limite_por_minuto=1
    )
    sem_token = api.post("/api/varrer", json={"url": PAGINA})
    assert sem_token.status_code == 403
    errado = api.post("/api/varrer", json={"url": PAGINA}, headers={"X-Garimpo-Token": "x"})
    assert errado.status_code == 403
    for _ in range(3):
        certo = api.post(
            "/api/varrer", json={"url": PAGINA}, headers={"X-Garimpo-Token": "segredo"}
        )
        assert certo.status_code == 200


def test_modo_publico_limita_downloads_simultaneos(web_site: WebFalsa) -> None:
    corpo = {"pagina": PAGINA, "arquivos": [{"url": f"{PAGINA}sem-medida.png"}]}
    api = _api_publica(web_site, max_downloads_simultaneos=1, limite_por_minuto=50)
    with api:
        api.app.state.jobs.ativos = lambda: 1  # type: ignore[attr-defined,method-assign]
        ocupado = api.post("/api/downloads", json=corpo)
    assert ocupado.status_code == 429


def test_fora_do_modo_publico_nada_disso_vale(web_site: WebFalsa) -> None:
    api = TestClient(
        criar_app(web_site.config(dominios_permitidos="so-este.exemplo", limite_por_minuto=1))
    )
    for _ in range(3):
        assert api.post("/api/varrer", json={"url": PAGINA}).status_code == 200


def test_limite_usa_o_cabecalho_configurado_e_ignora_x_forwarded_for(web_site: WebFalsa) -> None:
    api = _api_publica(web_site, limite_por_minuto=1, cabecalho_ip="True-Client-IP")
    corpo = {"url": PAGINA}
    ana = {"True-Client-IP": "203.0.113.7"}
    assert api.post("/api/varrer", json=corpo, headers=ana).status_code == 200
    # forjar X-Forwarded-For não troca de "balde": o limite segue o cabeçalho de confiança
    forjado = {**ana, "X-Forwarded-For": "198.51.100.99"}
    assert api.post("/api/varrer", json=corpo, headers=forjado).status_code == 429
    outro = {"True-Client-IP": "203.0.113.8"}
    assert api.post("/api/varrer", json=corpo, headers=outro).status_code == 200


def test_sem_cabecalho_configurado_x_forwarded_for_nao_conta(web_site: WebFalsa) -> None:
    api = _api_publica(web_site, limite_por_minuto=1)
    corpo = {"url": PAGINA}
    assert (
        api.post("/api/varrer", json=corpo, headers={"X-Forwarded-For": "1.1.1.1"}).status_code
        == 200
    )
    assert (
        api.post("/api/varrer", json=corpo, headers={"X-Forwarded-For": "2.2.2.2"}).status_code
        == 429
    )
