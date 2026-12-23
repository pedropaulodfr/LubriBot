"""Retomada de conversa depois de um restart do processo.

Incidente de 23/12/2026: a fachada só conhecia um passo depois de registrá-lo no
processo atual. Logo após reiniciar, a etapa salva era "desconhecida" e o
rascunho do usuário era apagado.

Aqui o bot é um ``TeleBot`` real (sem rede) e "reiniciar" é montar outro: os
rascunhos sobrevivem, os ``next_step_handlers`` não.
"""

from __future__ import annotations

import ast
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import telebot

from lubribot.bot import conversation_store
from lubribot.bot.handlers import add_manutencao_handle as manutencao
from lubribot.bot.handlers import add_veiculo_handle as veiculo
from lubribot.bot.handlers import ver_diagnostico_handle as diagnostico
from lubribot.bot.registry import registrar_handlers

CHAT = 10
HANDLERS = Path(__file__).resolve().parents[1] / "lubribot" / "bot" / "handlers"


@pytest.fixture(autouse=True)
def _rascunhos_em_memoria(monkeypatch):
    """Troca o banco por memória nos registros usados pelos handlers."""
    for registro in (manutencao._RASCUNHOS, veiculo._RASCUNHOS, diagnostico._ESTADOS):
        memoria = conversation_store.MemoryConversationRegistry(registro.fluxo, registro.modelo)
        for nome in ("_carregar", "_gravar", "_apagar", "idade_segundos"):
            monkeypatch.setattr(registro, nome, getattr(memoria, nome))
        # outros testes esvaziam o cadastro global de registros
        monkeypatch.setitem(conversation_store._REGISTRIES, f"{registro.fluxo}:sql", registro)


def _subir_bot():
    bot = telebot.TeleBot("123:teste", threaded=False)
    enviadas: list[str] = []

    def send_message(chat_id, text, **kwargs):
        enviadas.append(text)
        return SimpleNamespace(message_id=len(enviadas))

    bot.send_message = send_message
    facade = registrar_handlers(bot)
    return bot, facade, enviadas


def _enviar(bot, texto: str) -> None:
    usuario = {"id": CHAT, "is_bot": False, "first_name": "Teste"}
    bot.process_new_messages(
        [
            telebot.types.Message.de_json(
                {
                    "message_id": 1,
                    "date": 0,
                    "chat": {"id": CHAT, "type": "private"},
                    "from": usuario,
                    "text": texto,
                }
            )
        ]
    )


def _parar_em(etapa: str) -> None:
    manutencao._RASCUNHOS[CHAT] = manutencao.RascunhoManutencao(
        usuario_id=1, veiculo_id=1, data=date(2026, 12, 23), servico_id=1, km=53354
    )
    manutencao._RASCUNHOS.definir_etapa(CHAT, etapa)


def test_retoma_manutencao_sem_perder_o_rascunho():
    _parar_em("receber_resposta_mostrar_produtos")
    bot, _facade, enviadas = _subir_bot()

    _enviar(bot, "Não")

    assert any("custo" in texto for texto in enviadas)
    assert manutencao._RASCUNHOS[CHAT].km == 53354

    _enviar(bot, "120,50")  # o passo seguinte continua encadeado
    assert manutencao._RASCUNHOS[CHAT].custo == 120.5


def test_lista_de_produtos_reabre_apos_restart(monkeypatch):
    monkeypatch.setattr(
        manutencao,
        "get_all_produtos_manutencao",
        lambda usuario_id: [SimpleNamespace(descricao_completa="Óleo (000001)")],
    )
    _parar_em("receber_resposta_mostrar_produtos")
    bot, _facade, _enviadas = _subir_bot()
    _enviar(bot, "Sim")  # abre a lista, ainda sem confirmar

    bot, _facade, enviadas = _subir_bot()  # restart com a lista aberta
    _enviar(bot, "oi")

    assert "Selecione as opções:" in enviadas
    assert not any("custo" in texto for texto in enviadas)


def test_toda_etapa_de_fluxo_com_rascunho_e_conhecida_na_partida():
    _bot, facade, _enviadas = _subir_bot()
    faltando: list[str] = []
    for fluxo, arquivo in (
        ("manutencao", "add_manutencao_handle.py"),
        ("veiculo", "add_veiculo_handle.py"),
        ("diagnostico", "ver_diagnostico_handle.py"),
    ):
        arvore = ast.parse((HANDLERS / arquivo).read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if not (isinstance(no, ast.Call) and no.args):
                continue
            chamada = getattr(no.func, "attr", getattr(no.func, "id", ""))
            if chamada not in {
                "register_next_step_handler",
                "_perguntar_custo",
                "_perguntar_observacoes",
            }:
                continue
            etapa = getattr(no.args[-1], "id", None)
            if chamada == "register_next_step_handler":
                etapa = getattr(no.args[1], "id", None)
            # receber_veiculo do diagnóstico roda antes de existir rascunho.
            if etapa in (None, "proximo_passo") or (fluxo, etapa) == (
                "diagnostico",
                "receber_veiculo",
            ):
                continue
            if facade.obter_passo(etapa, fluxo) is None:
                faltando.append(f"{fluxo}:{etapa}")

    assert not faltando


def test_diagnostico_persiste_problema_e_resposta(monkeypatch):
    """``get`` devolve uma cópia do dict: sem regravar, o texto se perdia."""

    class _Sessao:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def query(self, *args):
            return self

        def filter(self, *args):
            return self

        def count(self):
            return 0

    monkeypatch.setattr(
        diagnostico, "get_database", lambda: SimpleNamespace(unit_of_work=lambda **kw: _Sessao())
    )
    monkeypatch.setattr(diagnostico, "send_and_delete", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        diagnostico,
        "get_gemini_client",
        lambda: SimpleNamespace(gerar=lambda prompt: "Troque a vela"),
    )
    diagnostico._ESTADOS[CHAT] = {"veiculo_id": 1, "veiculo_texto": "Moto", "usuario_id": 1}
    diagnostico._ESTADOS.definir_etapa(CHAT, "receber_problema")
    bot, _facade, _enviadas = _subir_bot()
    bot.send_chat_action = lambda *args, **kwargs: None

    _enviar(bot, "falhando")

    estado = diagnostico._ESTADOS[CHAT]
    assert estado["problema"] == "falhando"
    assert estado["diagnostico"] == "Troque a vela"
    assert diagnostico._ESTADOS.obter_etapa(CHAT) == "receber_resolucao"
