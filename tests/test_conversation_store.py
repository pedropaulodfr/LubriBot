"""Testes do registro de conversas (rascunhos persistidos)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace

import pytest

from lubribot.bot.conversation_store import (
    DraftMixin,
    MemoryConversationRegistry,
    get_registry,
    limpar_registros,
)


@pytest.fixture(autouse=True)
def _registros_limpos():
    limpar_registros()
    yield
    limpar_registros()


@dataclass
class RascunhoTeste(DraftMixin):
    __fluxo__ = "teste"

    usuario_id: int
    km: int | None = None
    data: date | None = None
    produtos: list[int] = field(default_factory=list)


def _registro() -> MemoryConversationRegistry:
    return get_registry("teste", RascunhoTeste, persistente=False)  # type: ignore[return-value]


class TestRascunho:
    def test_cria_e_le(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1, km=1000)

        carregado = registro.get(10)
        assert carregado.usuario_id == 1
        assert carregado.km == 1000

    def test_mutacao_e_persistida(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)

        rascunho = registro.get(10)
        rascunho.km = 45000

        # Nova leitura (simula outro handler) enxerga o valor.
        assert registro.get(10).km == 45000

    def test_mutacao_de_lista_e_persistida(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)

        rascunho = registro.get(10)
        rascunho.produtos = [1, 2, 3]

        assert registro.get(10).produtos == [1, 2, 3]

    def test_data_sobrevive_ao_ciclo(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1, data=date(2026, 2, 5))

        assert registro.get(10).data == date(2026, 2, 5)

    def test_versions_isoladas_por_chat(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1, km=100)
        registro[20] = RascunhoTeste(usuario_id=2, km=200)

        assert registro.get(10).km == 100
        assert registro.get(20).km == 200


class TestApiDict:
    def test_contains(self):
        registro = _registro()
        assert 10 not in registro
        registro[10] = RascunhoTeste(usuario_id=1)
        assert 10 in registro

    def test_get_com_default(self):
        assert _registro().get(99) is None
        assert _registro().get(99, "x") == "x"

    def test_pop_remove(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1, km=5)

        removido = registro.pop(10)
        assert removido.km == 5
        assert registro.get(10) is None
        assert registro.pop(10, None) is None

    def test_item_inexistente_gera_keyerror(self):
        try:
            _registro()[1]
        except KeyError:
            pass
        else:  # pragma: no cover
            raise AssertionError("esperava KeyError")


class TestEtapas:
    def test_guarda_proxima_etapa(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)

        registro.definir_etapa(10, "receber_km")
        assert registro.obter_etapa(10) == "receber_km"

    def test_sem_rascunho_nao_cria_linha(self):
        registro = _registro()
        registro.definir_etapa(10, "receber_km")
        assert registro.get(10) is None

    def test_limpar_apaga(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)

        assert registro.limpar(10) is True
        assert registro.limpar(10) is False

    def test_etapa_sobrevive_a_nova_instancia(self):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        registro.definir_etapa(10, "receber_km")

        assert registro.obter_etapa(10) == "receber_km"


class TestModeloDict:
    def test_estado_dict_roundtrip(self):
        registro = get_registry("diagnostico", dict, persistente=False)
        registro[10] = {"veiculo_id": 7, "problema": "barulho"}

        assert registro.get(10)["veiculo_id"] == 7
        registro[10] = {"veiculo_id": 7, "problema": "barulho", "resolvido": True}
        assert registro.get(10)["resolvido"] is True


class TestRegistroMemoizado:
    def test_get_registry_memoiza(self):
        primeiro = get_registry("teste-memo", RascunhoTeste, persistente=False)
        segundo = get_registry("teste-memo", RascunhoTeste, persistente=False)
        assert primeiro is segundo


class FakeBotFacade:
    """Bot mínimo: captura o callback do next_step e as mensagens enviadas."""

    def __init__(self) -> None:
        self.callback_registrado = None
        self.mensagens: list[dict] = []

    def register_next_step_handler(self, message, callback, *args, **kwargs):
        self.callback_registrado = (callback, args)

    def send_message(self, chat_id, text, **kwargs):
        self.mensagens.append({"chat_id": chat_id, "text": text, **kwargs})


def _msg(chat_id: int = 10, texto: str = "") -> SimpleNamespace:
    return SimpleNamespace(chat=SimpleNamespace(id=chat_id), text=texto)


class TestFacade:
    def _facade(self, monkeypatch, registros, *, ttl_minutos: int = 60):
        import lubribot.bot.facade as modulo

        if not isinstance(registros, list):
            registros = [registros]
        monkeypatch.setattr(modulo, "registros_ativos", lambda: list(registros))
        monkeypatch.setattr(
            modulo,
            "registro_por_fluxo",
            lambda fluxo: next((r for r in registros if r.fluxo == fluxo), None),
        )
        bot = FakeBotFacade()
        return modulo.BotFacade(bot, ttl_minutos=ttl_minutos), bot

    def test_registra_etapa_do_proximo_passo(self, monkeypatch):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, _bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo("teste")

        def receber_km(message):
            return message

        facade.register_next_step_handler(_msg(), receber_km)
        assert registro.obter_etapa(10) == "receber_km"

    def test_etapa_nao_vaza_para_outro_fluxo(self, monkeypatch):
        manutencao = _registro()
        veiculo = MemoryConversationRegistry("outro", RascunhoTeste)
        manutencao[10] = RascunhoTeste(usuario_id=1)
        veiculo[10] = RascunhoTeste(usuario_id=1)
        facade, _bot = self._facade(monkeypatch, [manutencao, veiculo])
        facade.definir_fluxo("teste")

        def receber_km(message):
            return message

        facade.register_next_step_handler(_msg(), receber_km)

        assert manutencao.obter_etapa(10) == "receber_km"
        assert veiculo.obter_etapa(10) is None  # fluxo errado não é tocado

    def test_comando_durante_passo_cancela_sem_chamar_passo(self, monkeypatch):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo("teste")
        chamadas: list[str] = []

        def receber_km(message):
            chamadas.append("chamou")

        facade.register_next_step_handler(_msg(), receber_km)
        callback, _args = bot.callback_registrado
        callback(_msg(texto="/cancelar"))

        assert chamadas == []
        assert registro.get(10) is None
        assert "cancelada" in bot.mensagens[0]["text"].lower()

    def test_botao_cancelar_durante_passo_cancela(self, monkeypatch):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo("teste")

        facade.register_next_step_handler(_msg(), lambda message: None)
        callback, _args = bot.callback_registrado
        callback(_msg(texto="❌ Cancelar"))

        assert registro.get(10) is None
        assert bot.mensagens

    def test_texto_normal_chama_o_passo(self, monkeypatch):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo("teste")
        recebido: list[str] = []

        facade.register_next_step_handler(_msg(), lambda message: recebido.append(message.text))
        callback, _args = bot.callback_registrado
        callback(_msg(texto="45000"))

        assert recebido == ["45000"]

    def test_etapa_sem_fluxo_usa_conversa_existente(self, monkeypatch):
        """Passos registrados em runtime (fluxo None) precisam gravar a etapa."""
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, _bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo(None)

        def receber_km(message):
            return message

        facade.register_next_step_handler(_msg(), receber_km)

        assert registro.obter_etapa(10) == "receber_km"

    def test_falha_de_persistencia_nao_impede_registro(self, monkeypatch):
        """Registro no telebot vem primeiro; erro de banco não pode travar o passo."""
        import lubribot.bot.facade as modulo

        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo("teste")

        def explode(_fluxo):
            raise RuntimeError("banco fora")

        monkeypatch.setattr(modulo, "registro_por_fluxo", explode)
        facade.register_next_step_handler(_msg(), lambda message: None)

        assert bot.callback_registrado is not None  # registrou mesmo com falha

    def test_retoma_passo_registrado_sem_fluxo_explicito(self, monkeypatch):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, _bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo(None)

        def receber_km(message):
            return "ok"

        facade.register_next_step_handler(_msg(), receber_km)
        retomada = facade.retomar(10)

        assert retomada is not None
        _registro_, etapa, callback = retomada
        assert etapa == "receber_km"
        assert callback(SimpleNamespace()) == "ok"

    def test_retoma_passo_salvo(self, monkeypatch):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, _bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo("teste")

        def receber_km(message):
            return "ok"

        facade.register_next_step_handler(_msg(), receber_km)
        retomada = facade.retomar(10)

        assert retomada is not None
        _registro_, etapa, callback = retomada
        assert etapa == "receber_km"
        assert callback(SimpleNamespace()) == "ok"

    def test_conversa_antiga_expira_e_nao_retoma(self, monkeypatch):
        from datetime import UTC, datetime, timedelta

        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, _bot = self._facade(monkeypatch, registro, ttl_minutos=60)
        facade.definir_fluxo("teste")

        def receber_km(message):
            return "ok"

        facade.register_next_step_handler(_msg(), receber_km)
        # Simula conversa parada há 2 horas.
        registro._atualizado[10] = datetime.now(UTC) - timedelta(minutes=120)

        assert facade.retomar(10) is None
        assert registro.get(10) is None  # descartada, não fica travando

    def test_etapa_desconhecida_descarta_conversa(self, monkeypatch):
        registro = _registro()
        registro[10] = RascunhoTeste(usuario_id=1)
        facade, _bot = self._facade(monkeypatch, registro)
        facade.definir_fluxo("teste")
        registro.definir_etapa(10, "passo_que_nao_existe")

        assert facade.retomar(10) is None
        assert registro.get(10) is None

    def test_sem_conversa_nao_retoma(self, monkeypatch):
        facade, _bot = self._facade(monkeypatch, _registro())
        assert facade.retomar(99) is None
