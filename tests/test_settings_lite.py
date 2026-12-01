"""Testes da configuração sem Pydantic (perfil lite / Android)."""

from __future__ import annotations

import pytest

from lubribot.config.settings_lite import Settings as LiteSettings

BASE = {
    "AMBIENTE": "PRODUÇÃO",
    "TOKEN": "123:prod-token",
    "STRING_CONNECTION": "postgresql://u:p@h:5432/db",
}


def _settings(**overrides) -> LiteSettings:
    env = dict(BASE)
    env.update(overrides)
    return LiteSettings(env=env)


class TestSelecaoDeAmbiente:
    def test_producao_usa_token_e_banco_de_producao(self):
        settings = _settings(TOKEN_QA="999:qa", STRING_CONNECTION_LOCAL="postgresql://qa")
        assert settings.is_producao is True
        assert settings.telegram_token == "123:prod-token"
        assert settings.database_url == "postgresql://u:p@h:5432/db"

    def test_ambiente_com_acento_e_normalizado(self):
        settings = _settings(AMBIENTE="Produção")
        assert settings.ambiente == "PRODUCAO"
        assert settings.ambiente_rotulo == "producao"

    def test_qa_usa_configuracao_local(self):
        settings = LiteSettings(
            env={
                "AMBIENTE": "QA",
                "TOKEN_QA": "999:qa",
                "STRING_CONNECTION_LOCAL": "postgresql://qa/db",
            }
        )
        assert settings.is_producao is False
        assert settings.telegram_token == "999:qa"
        assert settings.database_url == "postgresql://qa/db"

    def test_qa_sem_configuracao_cai_para_producao(self):
        settings = LiteSettings(env=dict(BASE, AMBIENTE="QA"))
        assert settings.telegram_token == "123:prod-token"


class TestValidacao:
    def test_producao_sem_token_falha(self):
        with pytest.raises(ValueError):
            LiteSettings(env={"AMBIENTE": "PRODUÇÃO", "STRING_CONNECTION": "postgresql://x"})

    def test_producao_sem_banco_falha(self):
        with pytest.raises(ValueError):
            LiteSettings(env={"AMBIENTE": "PRODUÇÃO", "TOKEN": "1:x"})

    def test_inteiro_invalido_falha(self):
        with pytest.raises(ValueError):
            _settings(INTERVALO_NOTIFICACAO="abc")

    def test_inteiro_fora_da_faixa_falha(self):
        with pytest.raises(ValueError):
            _settings(INTERVALO_NOTIFICACAO="0")

    def test_log_level_invalido_falha(self):
        with pytest.raises(ValueError):
            _settings(LOG_LEVEL="BARULHENTO")

    def test_booleano_invalido_falha(self):
        with pytest.raises(ValueError):
            _settings(NOTIFICACOES_HABILITADAS="talvez")


class TestDefaults:
    def test_valores_padrao(self):
        settings = _settings()
        assert settings.intervalo_notificacao_minutos == 60
        assert settings.intervalo_notificacao_segundos == 3600
        assert settings.intervalo_manutencao_padrao_dias == 180
        assert settings.intervalo_km_padrao is None
        assert settings.notificacoes_habilitadas is True
        assert settings.http_port == 10000
        assert settings.ia_diagnosticos_por_dia == 3
        assert settings.ia_dicas_por_dia == 10

    def test_leitura_de_opcionais(self):
        settings = _settings(
            INTERVALO_KM_PADRAO="10000",
            NOTIFICACOES_HABILITADAS="false",
            PORT="8080",
            LOG_LEVEL="debug",
        )
        assert settings.intervalo_km_padrao == 10000
        assert settings.notificacoes_habilitadas is False
        assert settings.http_port == 8080
        assert settings.log_level == "DEBUG"

    def test_segredos_sao_strings_simples(self):
        settings = _settings()
        assert isinstance(settings.telegram_token, str)
        assert isinstance(settings.database_url, str)
