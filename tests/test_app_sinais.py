"""O encerramento por sinal precisa parar também o polling do Telegram."""

import signal
import threading
from unittest.mock import MagicMock

from lubribot.app import Application


def test_sigterm_para_agendador_e_polling(monkeypatch):
    handlers = {}
    monkeypatch.setattr(signal, "signal", lambda s, h: handlers.__setitem__(s, h))
    app = Application.__new__(Application)
    app.stop_event = threading.Event()
    app.bot = MagicMock()

    app._instalar_sinais()
    handlers[signal.SIGTERM](signal.SIGTERM, None)

    assert app.stop_event.is_set()
    app.bot.stop_polling.assert_called_once_with()
