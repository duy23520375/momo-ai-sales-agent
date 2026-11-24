from typing import Any

from app.agent import llm as llm_module
from app.config import Settings


class _DummyLLM:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.bound_tools: list[Any] | None = None

    def bind_tools(self, tools: list[Any]) -> "_DummyLLM":
        self.bound_tools = tools
        return self


def test_settings_defaults_use_glm_5_3_flash_without_thinking() -> None:
    cfg = Settings(_env_file=None, glm_api_key="", google_api_key="")
    assert cfg.glm_model == "glm-5.3-flash"
    assert cfg.glm_thinking is False
    assert cfg.llm_mode_effective == "mock"


def test_get_llm_passes_glm_5_3_flash_and_thinking_disabled(monkeypatch: Any) -> None:
    captured: list[_DummyLLM] = []

    def fake_chat_openai(**kwargs: Any) -> _DummyLLM:
        inst = _DummyLLM(**kwargs)
        captured.append(inst)
        return inst

    fake_settings = Settings(
        _env_file=None,
        llm_mode="auto",
        glm_api_key="test-glm-key",
        google_api_key="",
    )
    monkeypatch.setattr(llm_module, "settings", fake_settings)
    monkeypatch.setattr(llm_module, "ChatOpenAI", fake_chat_openai)

    result = llm_module.get_llm([])
    assert len(captured) == 1
    assert captured[0].kwargs["model"] == "glm-5.3-flash"
    assert captured[0].kwargs["base_url"] == "https://api.z.ai/api/paas/v4/"
    assert captured[0].kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
    assert result is captured[0]
