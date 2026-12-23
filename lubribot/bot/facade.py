"""Fachada do bot: etapa por fluxo, saída por comando e retomada segura.

Problemas corrigidos aqui (vistos em produção no J4 Core):

1. **Etapa gravada no fluxo errado.** A fachada anotava a etapa em *qualquer*
   conversa ativa. Se o usuário tinha um rascunho de manutenção e abria outro
   fluxo que também registrava `receber_veiculo`, a etapa da manutenção era
   sobrescrita — e a retomada caía num passo que não combinava com os dados.
2. **Comandos engolidos pelo `next_step_handler`.** O telebot consome a mensagem
   antes dos handlers de comando; assim `/menu` e `/cancelar` viravam entrada do
   passo pendente. Agora toda mensagem de controle é interceptada e encerra a
   conversa.
3. **Retomada de conversa velha.** Rascunhos antigos eram retomados como se
   estivessem ativos. Agora existe TTL (``CONVERSA_TTL_MINUTOS``) e a conversa
   expirada é descartada.
"""

from __future__ import annotations

from typing import Any

from lubribot.bot.conversation_store import registro_por_fluxo, registros_ativos
from lubribot.utils.logging import get_logger

logger = get_logger(__name__)

TEXTOS_DE_SAIDA = {"cancelar", "❌ cancelar", "sair", "parar", "cancela"}
TTL_PADRAO_MINUTOS = 60


class BotFacade:
    def __init__(self, bot: Any, *, ttl_minutos: int | None = None) -> None:
        self._bot = bot
        self._passos: dict[str, tuple[str | None, Any]] = {}
        self._fluxo_atual: str | None = None
        self._ttl_minutos = ttl_minutos

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._bot, nome)

    # ------------------------------------------------------------------ fluxo
    def definir_fluxo(self, fluxo: str | None) -> None:
        """Informa qual fluxo está registrando handlers neste momento."""
        self._fluxo_atual = fluxo

    def _chave_passo(self, fluxo: str | None, nome: str) -> str:
        return f"{fluxo}:{nome}" if fluxo else nome

    def _ttl_segundos(self) -> int:
        if self._ttl_minutos is not None:
            return self._ttl_minutos * 60
        try:
            from lubribot.config.settings import get_settings

            return get_settings().conversa_ttl_minutos * 60
        except Exception:  # pragma: no cover - configuração indisponível
            return TTL_PADRAO_MINUTOS * 60

    # -------------------------------------------------------------- next step
    def registrar_passos(self, *callbacks) -> None:
        """Declara na partida os passos retomáveis do fluxo atual.

        Sem isto a etapa salva no banco é desconhecida logo após um restart e o
        rascunho acaba descartado.
        """
        for callback in callbacks:
            chave = self._chave_passo(self._fluxo_atual, callback.__name__)
            self._passos[chave] = (self._fluxo_atual, callback)

    def marcar_etapa(self, chat_id: int, callback) -> None:
        """Salva a etapa quando se espera um clique, e não uma mensagem."""
        self._persistir_etapa(chat_id, callback.__name__, self._fluxo_atual_de(callback))

    def _fluxo_atual_de(self, callback) -> str | None:
        """Fluxo em que o passo foi declarado (em runtime não há fluxo atual)."""
        for fluxo, registrado in self._passos.values():
            if registrado is callback:
                return fluxo
        return None

    def register_next_step_handler(self, message, callback, *args, **kwargs):
        """Registra o próximo passo e só então persiste a etapa.

        A ordem importa: a persistência toca o banco e, na rede instável do
        celular, podia demorar segundos. Como o usuário responde rápido, a
        mensagem chegava antes do registro e caía no handler genérico. Agora o
        registro no telebot é a primeira coisa que acontece.
        """
        fluxo = self._fluxo_atual
        nome = callback.__name__
        self._passos[nome] = (fluxo, callback)
        if fluxo:
            self._passos[self._chave_passo(fluxo, nome)] = (fluxo, callback)

        def _protegido(msg, *extras):
            texto = (getattr(msg, "text", "") or "").strip()
            if self._eh_saida(texto):
                self.encerrar_conversa(msg)
                return None
            return callback(msg, *extras)

        resultado = self._bot.register_next_step_handler(
            message, _protegido, *args, **kwargs
        )

        chat_id = getattr(getattr(message, "chat", None), "id", None)
        if chat_id is not None:
            self._persistir_etapa(chat_id, nome, fluxo)
        return resultado

    def _persistir_etapa(self, chat_id: int, etapa: str, fluxo: str | None) -> None:
        """Grava a etapa (best-effort): falha de banco não derruba o fluxo."""
        try:
            if fluxo:
                registro = registro_por_fluxo(fluxo)
                if registro is not None:
                    registro.definir_etapa(chat_id, etapa)
                return
            for registro in registros_ativos():
                if registro.tem_conversa(chat_id):
                    registro.definir_etapa(chat_id, etapa)
        except Exception:
            logger.exception("falha_ao_persistir_etapa", extra={"etapa": etapa})

    @staticmethod
    def _eh_saida(texto: str) -> bool:
        if not texto:
            return False
        return texto.startswith("/") or texto.lower() in TEXTOS_DE_SAIDA

    def encerrar_conversa(self, message) -> int:
        """Cancela a conversa ativa e devolve o menu ao usuário."""
        chat_id = getattr(getattr(message, "chat", None), "id", None)
        limpos = 0
        for registro in registros_ativos():
            if chat_id is not None and registro.limpar(chat_id):
                limpos += 1
        logger.info(
            "conversa_encerrada_por_comando",
            extra={"chat_id": chat_id, "rascunhos_limpos": limpos},
        )
        if chat_id is None:
            return limpos
        try:
            from lubribot.bot.keyboards.menu_principal_keyboard import menu_principal

            markup = menu_principal()
        except Exception:  # pragma: no cover
            markup = None
        texto = (
            "✅ Operação cancelada."
            if limpos
            else "ℹ️ Nenhuma operação em andamento. Escolha uma opção no menu."
        )
        self._bot.send_message(chat_id, texto, reply_markup=markup)
        return limpos

    # ---------------------------------------------------------------- retomada
    def obter_passo(self, etapa: str | None, fluxo: str | None = None):
        if not etapa:
            return None
        entrada = self._passos.get(self._chave_passo(fluxo, etapa))
        if entrada is None and fluxo is None:
            # compatibilidade: busca sem escopo (fluxos sem rascunho)
            entrada = self._passos.get(etapa)
        return entrada[1] if entrada else None

    def retomar(self, chat_id: int):
        """Retorna (registro, etapa, callback) de um fluxo pendente e válido."""
        ttl = self._ttl_segundos()
        for registro in registros_ativos():
            if not registro.tem_conversa(chat_id):
                continue

            idade = registro.idade_segundos(chat_id)
            if idade is not None and idade > ttl:
                registro.limpar(chat_id)
                logger.info(
                    "conversa_expirada",
                    extra={"chat_id": chat_id, "fluxo": registro.fluxo, "idade_s": round(idade)},
                )
                continue

            etapa = registro.obter_etapa(chat_id)
            entrada = self._passos.get(self._chave_passo(registro.fluxo, etapa or ""))
            if entrada is None and etapa:
                # Passos registrados em runtime ficam sem prefixo de fluxo.
                entrada = self._passos.get(etapa)
            if entrada is None:
                # Etapa desconhecida (código mudou): descarta para não travar.
                registro.limpar(chat_id)
                logger.warning(
                    "conversa_etapa_desconhecida",
                    extra={"chat_id": chat_id, "fluxo": registro.fluxo, "etapa": etapa},
                )
                continue
            return registro, etapa, entrada[1]
        return None
