"""Create or update the voice agent in Vapi, and make sure a phone number points at it.

Usage (from the project root, with .env filled in):

    python -m scripts.provision_vapi              # create/update assistant and number
    python -m scripts.provision_vapi --dry-run    # print the assistant config and exit

Safe to run repeatedly: the assistant is matched by name and updated in place,
and an existing Vapi phone number is reused rather than buying another.

Reads from the environment / .env:
    VAPI_API_KEY          private API key (required)
    VAPI_WEBHOOK_SECRET   shared secret the webhook checks (required)
    PUBLIC_BASE_URL       where this service is deployed (required)
    VAPI_MODEL_PROVIDER   default "anthropic"
    VAPI_MODEL            default "claude-haiku-5-5"
"""

import argparse
import json
import os
import sys

import httpx
from dotenv import load_dotenv

from app.voice.assistant import ASSISTANT_NAME, build_assistant_config

API = "https://api.vapi.ai"


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"Missing {name}. Set it in .env (see .env.example).")
    return value


def _check(response: httpx.Response) -> dict | list:
    if response.status_code >= 400:
        sys.exit(
            f"Vapi API error {response.status_code} on "
            f"{response.request.method} {response.request.url.path}:\n{response.text}"
        )
    return response.json()


def upsert_assistant(client: httpx.Client, config: dict) -> dict:
    assistants = _check(client.get("/assistant"))
    existing = next((a for a in assistants if a.get("name") == ASSISTANT_NAME), None)
    if existing:
        print(f"Updating assistant {existing['id']}")
        return _check(client.patch(f"/assistant/{existing['id']}", json=config))
    print("Creating assistant")
    return _check(client.post("/assistant", json=config))


def ensure_phone_number(client: httpx.Client, assistant_id: str) -> dict:
    numbers = _check(client.get("/phone-number"))
    existing = next((n for n in numbers if n.get("provider") == "vapi"), None)
    if existing:
        print(f"Pointing existing number {existing.get('number')} at the assistant")
        return _check(
            client.patch(
                f"/phone-number/{existing['id']}",
                json={"assistantId": assistant_id},
            )
        )
    print("Requesting a free Vapi phone number")
    return _check(
        client.post(
            "/phone-number",
            json={
                "provider": "vapi",
                "numberDesiredAreaCode": "any",
                "name": "Patient registration line",
                "assistantId": assistant_id,
            },
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print the config, change nothing")
    args = parser.parse_args()

    load_dotenv()
    config = build_assistant_config(
        _require("PUBLIC_BASE_URL"),
        _require("VAPI_WEBHOOK_SECRET"),
        model_provider=os.environ.get("VAPI_MODEL_PROVIDER", "anthropic"),
        model=os.environ.get("VAPI_MODEL", "claude-haiku-5-5"),
    )

    if args.dry_run:
        redacted = json.loads(json.dumps(config).replace(_require("VAPI_WEBHOOK_SECRET"), "***"))
        print(json.dumps(redacted, indent=2))
        return

    headers = {"Authorization": f"Bearer {_require('VAPI_API_KEY')}"}
    with httpx.Client(base_url=API, headers=headers, timeout=60) as client:
        assistant = upsert_assistant(client, config)
        number = ensure_phone_number(client, assistant["id"])

    print()
    print(f"Assistant : {assistant['id']}  ({config['model']['provider']} / {config['model']['model']})")
    print(f"Webhook   : {config['server']['url']}")
    print(f"Phone     : {number.get('number')}  (status: {number.get('status')})")


if __name__ == "__main__":
    main()
