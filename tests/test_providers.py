"""Provider selection tests: no network, no real keys."""
import os
import tempfile
from types import SimpleNamespace
from pathlib import Path

from src import llm
from src.schemas import AdvisorResponse


def test_big_pickle_is_first_provider(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.setenv("OPENCODE_API_KEY", "placeholder")
    monkeypatch.setenv("NUMES_API_KEY", "placeholder")
    assert llm.provider_mode() == ("bigpickle", "placeholder", "https://opencode.ai/zen/v1")
    assert llm.provider_model("bigpickle") == "big-pickle"


def test_generic_override_wins(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "placeholder")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "my-model")
    monkeypatch.setenv("OPENCODE_API_KEY", "placeholder")
    assert llm.provider_mode() == ("custom", "placeholder", "https://example.invalid/v1")
    assert llm.provider_model("custom") == "my-model"


def test_all_provider_modes_are_valid_advisor_modes():
    for mode in ("bigpickle", "numes", "gemini", "groq", "openai", "custom", "offline"):
        response = AdvisorResponse(summary="s", explanation="e", next_steps=[], mode=mode)
        assert response.mode == mode


def test_offline_when_no_key(monkeypatch):
    for name in ("LLM_API_KEY", "OPENCODE_API_KEY", "NUMES_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_load_dotenv", lambda: None)
    assert llm.provider_mode() == ("offline", None, None)


def test_dotenv_ignores_unknown_names(monkeypatch):
    with tempfile.TemporaryDirectory() as temp_dir:
        env_file = Path(temp_dir) / ".env"
        env_file.write_text("TOTALLY_UNRELATED=example\nGEMINI_API_KEY=placeholder\n", encoding="utf-8")
        monkeypatch.setattr(llm, "_dotenv_path", lambda: env_file)
        for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "OPENCODE_API_KEY", "NUMES_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "TOTALLY_UNRELATED"):
            monkeypatch.delenv(name, raising=False)
        llm._load_dotenv()
        assert llm.provider_mode()[0] == "gemini"
        assert "TOTALLY_UNRELATED" not in os.environ


def test_provider_failure_falls_through_in_order_and_reports_success(monkeypatch):
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "OPENCODE_API_KEY", "NUMES_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_load_dotenv", lambda: None)
    monkeypatch.setenv("OPENCODE_API_KEY", "pickle")
    monkeypatch.setenv("NUMES_API_KEY", "numes")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini")
    calls = []

    class FakeClient:
        def __init__(self, *, api_key, base_url, **kwargs):
            self.api_key = api_key
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **kwargs):
            calls.append(self.api_key)
            if self.api_key != "gemini":
                raise RuntimeError("provider unavailable")
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"summary":"ok","explanation":"grounded","next_steps":[]}'))])

    monkeypatch.setattr("openai.OpenAI", FakeClient)
    response = llm.explain_with_provider(None, None, None)
    assert calls == ["pickle", "numes", "gemini"]
    assert response.mode == "gemini"
    assert response.summary == "ok"


def test_all_provider_failures_use_offline_and_name_attempts(monkeypatch):
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "OPENCODE_API_KEY", "NUMES_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_load_dotenv", lambda: None)
    monkeypatch.setenv("OPENCODE_API_KEY", "pickle")
    monkeypatch.setenv("NUMES_API_KEY", "numes")
    calls = []

    class FakeClient:
        def __init__(self, *, api_key, **kwargs):
            self.api_key = api_key
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **kwargs):
            calls.append(self.api_key)
            raise RuntimeError("offline")

    monkeypatch.setattr("openai.OpenAI", FakeClient)
    response = llm.explain_with_provider(None, None, None)
    assert calls == ["pickle", "numes"]
    assert response.mode == "offline"
    assert "bigpickle (RuntimeError)" in response.explanation
    assert "numes (RuntimeError)" in response.explanation
