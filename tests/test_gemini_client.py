"""Testes do cliente Gemini (SDK e REST)."""

from __future__ import annotations

import types

import pytest

from lubribot.integrations.gemini import GeminiClient


class FakeSDK:
    def __init__(self, texto: str = "  dica do sdk  ") -> None:
        self.texto = texto
        self.prompts: list[str] = []

    def generate_content(self, prompt: str):
        self.prompts.append(prompt)
        return types.SimpleNamespace(text=self.texto)


class FakeResposta:
    def __init__(self, status_code: int = 200, payload=None, texto: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = texto

    def json(self):
        return self._payload


class TestTransporteSDK:
    def test_usa_sdk_quando_disponivel(self):
        cliente = GeminiClient("chave")
        fake = FakeSDK()
        cliente._sdk = fake

        assert cliente.usa_sdk is True
        assert cliente.gerar("prompt") == "dica do sdk"
        assert fake.prompts == ["prompt"]

    def test_resposta_vazia_do_sdk_vira_string_vazia(self):
        cliente = GeminiClient("chave")
        cliente._sdk = FakeSDK(texto=None)
        assert cliente.gerar("x") == ""


class TestTransporteREST:
    def test_chama_api_via_requests(self, monkeypatch):
        import requests

        capturado = {}

        def fake_post(url, params=None, json=None, timeout=None):
            capturado.update(url=url, params=params, json=json, timeout=timeout)
            return FakeResposta(
                payload={"candidates": [{"content": {"parts": [{"text": "  resposta rest  "}]}}]}
            )

        monkeypatch.setattr(requests, "post", fake_post)

        cliente = GeminiClient("minha-chave")
        cliente._sdk = None
        texto = cliente.gerar("diagnostique isso")

        assert texto == "resposta rest"
        assert "gemini-2.5-flash" in capturado["url"]
        assert capturado["params"] == {"key": "minha-chave"}
        assert capturado["json"]["contents"][0]["parts"][0]["text"] == "diagnostique isso"
        assert capturado["timeout"] == 90

    def test_erro_http_levanta_runtime_error(self, monkeypatch):
        import requests

        monkeypatch.setattr(
            requests,
            "post",
            lambda *a, **k: FakeResposta(status_code=429, texto="rate limit"),
        )
        cliente = GeminiClient("chave")
        cliente._sdk = None

        with pytest.raises(RuntimeError, match="429"):
            cliente.gerar("x")

    def test_payload_inesperado_levanta_runtime_error(self, monkeypatch):
        import requests

        monkeypatch.setattr(
            requests, "post", lambda *a, **k: FakeResposta(payload={"foo": "bar"})
        )
        cliente = GeminiClient("chave")
        cliente._sdk = None

        with pytest.raises(RuntimeError, match="inesperada"):
            cliente.gerar("x")


class TestSemChave:
    def test_sem_api_key_falha_antes_de_rede(self):
        cliente = GeminiClient(None)
        assert cliente.usa_sdk is False
        with pytest.raises(RuntimeError, match="GEMINI_ApiKey"):
            cliente.gerar("x")
