"""The assistant configuration that gets sent to the voice platform."""

from app.voice.assistant import build_assistant_config, load_prompt
from app.voice.tools import HANDLERS, TOOL_DEFINITIONS


def config() -> dict:
    return build_assistant_config(
        "https://example.test/", "s3cret", model_provider="anthropic", model="some-model"
    )


def test_prompt_is_sent_without_engineering_comments():
    prompt = load_prompt()
    assert "<!--" not in prompt and "-->" not in prompt
    assert prompt.startswith("# Who you are")
    assert '{{"now" | date:' in prompt  # today's date is injected per call


def test_every_defined_tool_has_a_handler_and_is_mentioned_in_the_prompt():
    prompt = load_prompt()
    for definition in TOOL_DEFINITIONS:
        assert definition["name"] in HANDLERS
        assert definition["name"] in prompt


def test_tools_point_at_the_webhook_with_the_secret():
    tools = config()["model"]["tools"]
    functions = [tool for tool in tools if tool["type"] == "function"]
    assert [tool["function"]["name"] for tool in functions] == [d["name"] for d in TOOL_DEFINITIONS]
    for tool in functions:
        assert tool["server"]["url"] == "https://example.test/vapi/webhook"
        assert tool["server"]["headers"] == {"X-Vapi-Secret": "s3cret"}
    assert any(tool["type"] == "endCall" for tool in tools)


def test_webhook_receives_tool_calls_and_call_reports():
    assert set(config()["serverMessages"]) == {"tool-calls", "end-of-call-report"}
