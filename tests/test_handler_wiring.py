"""Regressões de fiação dos handlers.

O bug de 30/11/2026: ``_perguntar_custo`` estava no escopo do módulo e referenciava
``receber_custo``, que só existe dentro de ``add_manutencao_handle``. Resultado:
``NameError`` em produção, o passo de custo nunca era registrado e o usuário caía
no handler genérico ("Não entendi").

Estes testes cobrem as duas pontas:
1. análise estática — nenhuma função de módulo pode referenciar função aninhada de
   outro escopo;
2. comportamento — os helpers registram exatamente o callback recebido.
"""

from __future__ import annotations

import ast
from pathlib import Path

BASE_HANDLERS = Path(__file__).resolve().parents[1] / "lubribot" / "bot" / "handlers"


def _funcoes_por_escopo(arvore: ast.Module) -> dict[str, set[str]]:
    """Mapeia nome da função externa -> nomes definidos aninhados nela."""
    mapa: dict[str, set[str]] = {}
    for funcao in [n for n in arvore.body if isinstance(n, ast.FunctionDef)]:
        aninhadas = {
            n.name
            for n in ast.walk(funcao)
            if isinstance(n, ast.FunctionDef) and n is not funcao
        }
        mapa[funcao.name] = aninhadas
    return mapa


class TestSemReferenciaAninhadaInvalida:
    def test_nenhuma_funcao_de_modulo_usa_funcao_de_outro_escopo(self):
        problemas: list[str] = []
        for arquivo in sorted(BASE_HANDLERS.glob("*.py")):
            arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
            por_funcao = _funcoes_por_escopo(arvore)
            todas_aninhadas = set().union(*por_funcao.values()) if por_funcao else set()

            for funcao in [n for n in arvore.body if isinstance(n, ast.FunctionDef)]:
                permitidas = por_funcao.get(funcao.name, set())
                usadas = {
                    n.id
                    for n in ast.walk(funcao)
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                }
                invalidas = sorted(usadas & (todas_aninhadas - permitidas))
                if invalidas:
                    problemas.append(
                        f"{arquivo.name}:{funcao.lineno} {funcao.name} usa {invalidas}"
                    )
        assert not problemas, "referências a funções de outro escopo: " + "; ".join(problemas)


class FakeBotRegistro:
    def __init__(self) -> None:
        self.callback = None
        self.mensagens: list[str] = []

    def send_message(self, chat_id, text, **kwargs):
        self.mensagens.append(text)

    def register_next_step_handler(self, message, callback, *args, **kwargs):
        self.callback = callback


class TestHelpersDeManutencao:
    def _mensagem(self):
        from types import SimpleNamespace

        return SimpleNamespace(chat=SimpleNamespace(id=10), text="")

    def test_perguntar_custo_registra_callback_recebido(self):
        from lubribot.bot.handlers import add_manutencao_handle as modulo

        bot = FakeBotRegistro()
        chamado: list[str] = []

        def proximo(message):
            chamado.append("ok")

        modulo._perguntar_custo(bot, self._mensagem(), proximo)

        assert bot.callback is proximo
        assert any("custo" in texto.lower() for texto in bot.mensagens)

    def test_perguntar_observacoes_registra_callback_recebido(self):
        from lubribot.bot.handlers import add_manutencao_handle as modulo

        bot = FakeBotRegistro()
        sentinela = lambda message: None  # noqa: E731
        modulo._perguntar_observacoes(bot, self._mensagem(), sentinela)

        assert bot.callback is sentinela
        assert any("observa" in texto.lower() for texto in bot.mensagens)
