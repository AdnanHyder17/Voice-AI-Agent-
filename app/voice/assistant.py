"""Builds the Vapi assistant configuration from the prompt and tool definitions.

Keeping the whole agent in code (rather than clicked together in a dashboard)
means it is reviewable, versioned, and reproducible on a fresh Vapi account
with one command: see scripts/provision_vapi.py.
"""

import re
from pathlib import Path
from typing import Any

from app.voice.tools import TOOL_DEFINITIONS

ASSISTANT_NAME = "Patient Registration Agent"
PROMPT_PATH = Path(__file__).with_name("prompt.md")

FIRST_MESSAGE = (
    "Thank you for calling Riverside Family Clinic. This is Ava, and I can get you "
    "registered as a new patient. To start, may I have your first and last name?"
)

# What the caller hears while each tool runs, and if the request to our server fails.
# An empty request-start keeps quick lookups silent instead of saying "one moment".
_TOOL_SPEECH = {
    "lookup_patient": {"start": "", "failed": ""},
    "validate_patient": {
        "start": "One moment while I check that.",
        "failed": "I'm sorry, I'm having trouble reaching our system.",
    },
    "save_patient": {
        "start": "One moment while I save that.",
        "failed": "I'm sorry, I'm having trouble reaching our system right now.",
    },
}


def load_prompt() -> str:
    """The system prompt with the engineering comments removed."""
    text = PROMPT_PATH.read_text(encoding="utf-8")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _server(base_url: str, secret: str) -> dict[str, Any]:
    return {
        "url": f"{base_url.rstrip('/')}/vapi/webhook",
        "timeoutSeconds": 20,
        "headers": {"X-Vapi-Secret": secret},
    }


def _function_tool(definition: dict[str, Any], server: dict[str, Any]) -> dict[str, Any]:
    speech = _TOOL_SPEECH[definition["name"]]
    return {
        "type": "function",
        "function": definition,
        "server": server,
        "messages": [
            {"type": "request-start", "content": speech["start"]},
            {"type": "request-failed", "content": speech["failed"]},
        ],
    }


def build_assistant_config(
    base_url: str, secret: str, *, model_provider: str, model: str
) -> dict[str, Any]:
    server = _server(base_url, secret)
    tools = [_function_tool(definition, server) for definition in TOOL_DEFINITIONS]
    # Built-in hang-up tool. The model says its own goodbye first, so the tool is silent.
    tools.append({"type": "endCall", "messages": [{"type": "request-start", "content": ""}]})

    return {
        "name": ASSISTANT_NAME,
        "firstMessage": FIRST_MESSAGE,
        "firstMessageMode": "assistant-speaks-first",
        "model": {
            "provider": model_provider,
            "model": model,
            "temperature": 0.3,  # low: follow the procedure, but don't sound canned
            "messages": [{"role": "system", "content": load_prompt()}],
            "tools": tools,
        },
        "voice": {"provider": "vapi", "voiceId": "Clara"},
        # "multi" lets one call switch between English and Spanish.
        "transcriber": {"provider": "deepgram", "model": "nova-3", "language": "multi"},
        "server": server,
        "serverMessages": ["tool-calls", "end-of-call-report"],
        "endCallMessage": "Thanks for calling. Goodbye.",
        "maxDurationSeconds": 600,  # cost guard: no call runs longer than 10 minutes
        "backgroundSound": "off",
    }
