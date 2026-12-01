"""Configuração compartilhada dos testes.

Os testes de domínio/notificação não tocam banco nem Telegram: usam dublês que
implementam as portas. Testes de integração com Postgres ficam marcados com
``@pytest.mark.integration`` e são pulados quando não há
``LUBRIBOT_TEST_DATABASE_URL``.

O fixture autouse limpa variáveis de ambiente relevantes: módulos legados já
chamaram ``load_dotenv`` no import, o que injetava credenciais no ``os.environ``
e contaminava os testes de configuração.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

_VARIAVEIS_DE_AMBIENTE = (
    "AMBIENTE",
    "TOKEN",
    "TOKEN_QA",
    "STRING_CONNECTION",
    "STRING_CONNECTION_LOCAL",
    "NOTIFICACOES_HABILITADAS",
    "INTERVALO_NOTIFICACAO",
    "INTERVALO_MANUTENCAO_DIAS",
    "INTERVALO_KM_PADRAO",
    "CONVERSA_TTL_MINUTOS",
    "IA_DIAGNOSTICOS_DIA",
    "IA_DICAS_DIA",
    "DEBUG_COMMANDS",
    "GEMINI_ApiKey",
    "AWS_AccessKey",
    "AWS_SecretKey",
    "AWS_Region",
    "AWS_BucketName",
    "DB_SSL_CA",
    "DB_SSL_VERIFY",
)


@pytest.fixture(autouse=True)
def _ambiente_isolado(monkeypatch):
    """Impede que ``.env``/imports vazem credenciais entre testes."""
    for chave in _VARIAVEIS_DE_AMBIENTE:
        monkeypatch.delenv(chave, raising=False)
    yield
