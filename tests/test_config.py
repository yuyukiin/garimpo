from __future__ import annotations

import pytest

from garimpo.config import Config


def test_config_le_variaveis_de_ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GARIMPO_CONCORRENCIA", "16")
    monkeypatch.setenv("GARIMPO_TIMEOUT", "4.5")
    monkeypatch.setenv("GARIMPO_PERMITIR_REDE_LOCAL", "sim")
    monkeypatch.setenv("GARIMPO_RESPEITAR_ROBOTS", "0")
    config = Config.do_ambiente()
    assert (config.concorrencia, config.timeout) == (16, 4.5)
    assert config.permitir_rede_local is True
    assert config.respeitar_robots is False


def test_config_valor_invalido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GARIMPO_CONCORRENCIA", "muitas")
    with pytest.raises(ValueError, match="GARIMPO_CONCORRENCIA"):
        Config.do_ambiente()


@pytest.mark.parametrize("campo", [{"concorrencia": 0}, {"tentativas": 0}, {"timeout": 0}])
def test_config_valida_limites(campo: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        Config(**campo)  # type: ignore[arg-type]


def test_config_imutavel_e_com() -> None:
    base = Config()
    nova = base.com(concorrencia=2)
    assert base.concorrencia == 8 and nova.concorrencia == 2
    with pytest.raises(AttributeError):
        base.concorrencia = 3  # type: ignore[misc]


def test_dominios_permitidos_sao_normalizados() -> None:
    cfg = Config(dominios_permitidos=" Exemplo.com, .Outro.org ,, ")
    assert cfg.dominios == ("exemplo.com", "outro.org")
    assert Config().dominios == ()


def test_modo_publico_pelo_ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GARIMPO_PUBLICO", "1")
    monkeypatch.setenv("GARIMPO_LIMITE_POR_MINUTO", "7")
    monkeypatch.setenv("GARIMPO_TOKEN", "abc")
    cfg = Config.do_ambiente()
    assert cfg.publico and cfg.limite_por_minuto == 7 and cfg.token == "abc"
    assert "abc" not in repr(cfg)


@pytest.mark.parametrize("campo", ["limite_por_minuto", "max_downloads_simultaneos"])
def test_limites_do_modo_publico_precisam_ser_positivos(campo: str) -> None:
    with pytest.raises(ValueError):
        Config(**{campo: 0})
