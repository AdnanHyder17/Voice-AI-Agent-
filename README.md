# Voice AI Agent: Patient Registration

A phone agent that registers new patients by natural conversation, saves them to a database, and exposes the records through a REST API and a small dashboard.

| | |
|---|---|
| **Phone number** | **+1 (978) 330-9089** |
| **API base URL** | https://voice-ai-agent-ivory-tau.vercel.app |
| **Dashboard** | https://voice-ai-agent-ivory-tau.vercel.app/dashboard |
| **Interactive API docs** | https://voice-ai-agent-ivory-tau.vercel.app/docs |

No credentials are needed to call the number, use the API or open the dashboard. All data is fictional; please do not enter real patient details.

## Trying it

1. Call the number. The agent ("Ava") asks for your name, date of birth, sex, phone number and address, offers the optional items, reads everything back, and saves once you confirm.
2. Open the dashboard or `GET /patients` to see the record. Click a patient in the dashboard to see the call transcript.
3. Call again and give the same phone number. The agent recognises the existing record and offers to update it instead of creating a duplicate.

Things worth trying on a call: correct a spelling during the read-back, give a birth date in the future, give a 3-digit phone number, answer several questions in one sentence, say "let's start over", or say "hablo español".

## Architecture

```mermaid
flowchart LR
    Caller((Caller)) <-->|phone call| Vapi["Vapi<br/>telephony, speech-to-text,<br/>LLM, text-to-speech"]
    Vapi -->|"POST /vapi/webhook<br/>tool calls, end-of-call report"| Webhook
    Client["API clients"] --> Rest
    Browser["Dashboard"] --> Rest
    subgraph Service["FastAPI service on Vercel"]
        Webhook["Voice webhook<br/>app/voice"]
        Rest["REST API<br/>app/api"]
        Services["Service layer<br/>app/services"]
        Schemas["Validation<br/>app/schemas.py"]
        Repo["Repository<br/>app/repository.py"]
        Webhook --> Services
        Rest --> Services
        Services --> Schemas
        Services --> Repo
    end
    Repo --> DB[("Neon Postgres")]
```

The voice agent and the REST API are two entry points into the same service layer, so a record saved by phone passes exactly the same validation as one sent to `POST /patients`.

| Layer | Where | Responsibility |
|---|---|---|
| Telephony and speech | Vapi (hosted) | Phone number, speech-to-text, LLM turn-taking, text-to-speech |
| Conversation logic | [app/voice/prompt.md](app/voice/prompt.md), [app/voice/assistant.py](app/voice/assistant.py) | The system prompt and the assistant configuration, kept in code |
| Voice boundary | [app/voice/webhook.py](app/voice/webhook.py), [app/voice/tools.py](app/voice/tools.py) | Understands Vapi's message format; runs the three tools |
| REST API | [app/api/](app/api/) | Thin routes and the response envelope |
| Business rules | [app/services/](app/services/), [app/schemas.py](app/schemas.py) | Create, update, soft-delete, call logging; all validation |
| Data | [app/models.py](app/models.py), [app/repository.py](app/repository.py), [app/db.py](app/db.py) | Tables, constraints and queries |

### How a call works

The LLM leads the conversation. The server decides what is valid and what gets saved. The agent has three tools, each an HTTP call to `/vapi/webhook`:

| Tool | When the agent calls it | What the server does |
|---|---|---|
| `lookup_patient` | After confirming the caller's phone number | Finds an existing record with that number (duplicate detection) |
| `validate_patient` | Once all details are collected, before the read-back | Runs the API's validators and names each invalid or missing field |
| `save_patient` | Only after the caller confirms the read-back | Creates or updates the patient and links the call to it |

Each tool replies with a short instruction that starts with a status, for example `NOT VALID YET. date_of_birth: Date of birth cannot be in the future.` The agent uses it to re-ask for that one field. When the call ends, Vapi sends an end-of-call report and the transcript is stored in `call_logs`.

### Prompt engineering

The full system prompt is in [app/voice/prompt.md](app/voice/prompt.md). Each section carries a comment explaining why it exists; the comments are stripped before the prompt is sent to the model. The main ideas:

- **Written for the ear.** One question per turn, short sentences, no lists, varied acknowledgements.
- **Speech-to-text is lossy.** The agent asks callers to spell their last name and says back names, phone numbers, emails and member IDs character by character.
- **Validation rules appear twice on purpose.** The prompt states them so a future birth date is caught in the same turn. The server remains the authority.
- **The agent never claims success it has not been told about.** It says "you're all set" only after `save_patient` returns `SAVED`, and apologises honestly if the save fails.

## Tech stack and why

| Choice | Reason |
|---|---|
| **Vapi** | Handles telephony, speech-to-text, text-to-speech and interruptions, and includes a free U.S. number. That left the time for the prompt, tools and backend. |
| **Claude Haiku** as the LLM | Fast enough for voice turn-taking and reliable at tool calling. The model is one environment variable, so it is easy to swap. |
| **Python + FastAPI** | Pydantic gives declarative validation that is shared by the API and the voice tools, and FastAPI generates the OpenAPI docs. |
| **SQLAlchemy** | One set of models runs on SQLite (local, tests) and Postgres (production). |
| **Neon Postgres** | Serverless functions have no persistent disk, so SQLite cannot be used in production. Neon is a free managed Postgres. |
| **Vercel** | Free hosting with deploy-on-push and no credit card. Each request runs as a serverless function. |

## REST API

Every response uses the same envelope:

```json
{ "data": { "...": "..." }, "error": null }
{ "data": null, "error": { "code": "validation_error", "message": "One or more fields are invalid.", "fields": { "zip_code": "ZIP code must be 5 digits, or ZIP+4 in the form 12345-6789." } } }
```

| Method | Endpoint | Description |
|---|---|---|
| GET | `/patients` | List patients. Optional filters: `?last_name=`, `?date_of_birth=`, `?phone_number=` |
| GET | `/patients/{id}` | Get one patient |
| POST | `/patients` | Create a patient (201) |
| PUT | `/patients/{id}` | Update a patient; send only the fields that change |
| DELETE | `/patients/{id}` | Soft-delete (sets `deleted_at`; the row is kept) |
| GET | `/patients/{id}/calls` | Calls linked to the patient, with transcripts |
| GET | `/health` | Liveness and database check |
| POST | `/vapi/webhook` | Called by Vapi only; requires the shared secret |

Status codes: 200, 201, 400 (malformed JSON, bad id or query parameter), 401 (webhook without the secret), 404, 405, 422 (invalid field values), 500.

Inputs are normalised before validation: `(415) 555-0134` becomes `4155550134`, `California` becomes `CA`, and dates are accepted as `MM/DD/YYYY` or `YYYY-MM-DD`. Unknown fields are rejected.

```bash
curl https://voice-ai-agent-ivory-tau.vercel.app/patients?last_name=Sample

curl -X POST https://voice-ai-agent-ivory-tau.vercel.app/patients \
  -H "Content-Type: application/json" \
  -d '{"first_name":"Alex","last_name":"Example","date_of_birth":"02/14/1988","sex":"Other","phone_number":"212-555-0142","address_line_1":"1 Test Road","city":"Albany","state":"New York","zip_code":"12207"}'
```

## Data model

`patients` holds every field in the brief, plus `deleted_at`. `call_logs` holds one row per call: outcome (`registered`, `updated`, `abandoned`, `failed`), end reason, summary and transcript, linked to the patient when one was saved.

The database enforces the model itself, not just the application: `NOT NULL` on required columns, `CHECK` constraints for name length, the sex values, the state codes, 10-digit phone numbers and ZIP length, a foreign key from calls to patients, and indexes on `last_name` and `phone_number`. Two fictional seed patients are inserted when the table is empty.

## Edge cases

| Situation | What happens |
|---|---|
| Invalid value (future birth date, 3-digit phone) | The agent says what is wrong and asks again for that field only. The server rejects it independently. |
| Correction during the read-back | Only that field is changed and confirmed; the whole record is not read again. |
| Caller wants to start over | The agent confirms once, then restarts from the name. |
| Call drops before confirmation | Nothing is saved. The end-of-call report stores the transcript with the outcome `abandoned`. |
| Database write fails | The tool returns `NOT SAVED` instead of an HTTP error, so the agent apologises, retries once, and asks the caller to call back if it fails again. |
| Server unreachable or slow | Vapi plays a spoken fallback ("I'm having trouble reaching our system"). |
| `save_patient` called twice in one call | The second call updates the patient created by the first; no duplicate is created. |
| Returning caller | `lookup_patient` finds the record by phone number and the agent offers to update it. |

## Observability

Every tool call, the final saved payload and the end-of-call transcript are logged to stdout as one JSON object per line (`tool_call`, `patient_saved`, `call_ended`). On Vercel these appear under the project's Logs tab. Transcripts are also stored in `call_logs`.

## Running locally

Developed and tested on Python 3.13.

```bash
git clone https://github.com/AdnanHyder17/Voice-AI-Agent-.git
cd Voice-AI-Agent-
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp .env.example .env
uvicorn app.main:app --reload
```

The API is then at http://localhost:8000, with the dashboard at `/dashboard` and the docs at `/docs`. By default it uses a SQLite file in `data/`.

Run the tests (117, on an in-memory database):

```bash
python -m pytest
```

### Environment variables

| Variable | Required | Purpose |
|---|---|---|
| `DATABASE_URL` | No | Defaults to `sqlite:///./data/patients.db`. In production, the Neon Postgres connection string. |
| `VAPI_WEBHOOK_SECRET` | For calls | Shared secret Vapi sends with each webhook request. With none set, the webhook refuses every request. |
| `PUBLIC_BASE_URL` | For provisioning | Public URL of this service, used as the webhook address. |
| `VAPI_API_KEY` | For provisioning | Vapi private API key. Used only by the provisioning script, never by the server. |
| `VAPI_MODEL_PROVIDER`, `VAPI_MODEL` | No | LLM used by the agent. Default `anthropic` / `claude-haiku-5-5`. |
| `SEED_DATA` | No | Insert two demo patients when the table is empty. Default `true`. |
| `LOG_LEVEL` | No | Default `INFO`. |

### Deploying your own copy

1. Create a Neon database and copy its connection string.
2. Import the repository into Vercel and set `DATABASE_URL` and `VAPI_WEBHOOK_SECRET` as environment variables. [index.py](index.py) is the entry point.
3. Put `VAPI_API_KEY`, `VAPI_WEBHOOK_SECRET` and `PUBLIC_BASE_URL` in a local `.env`, then run:

```bash
python -m scripts.provision_vapi
```

This creates or updates the Vapi assistant from the prompt and tool definitions in this repository and attaches a phone number to it. It is safe to run again after changing the prompt.

## Known limitations and trade-offs

- **The API and dashboard have no authentication**, so reviewers can test without credentials. Only the voice webhook is protected. A real deployment would need authentication and HIPAA controls.
- **Name spellings depend on speech-to-text.** The agent asks for spellings and reads them back, but a mishearing the caller does not correct is saved as heard.
- **Phone validation checks for exactly 10 digits** and does not apply area-code rules, so test numbers such as 555-numbers are accepted.
- **Duplicate detection uses the phone number only.** Family members who share a number are treated as one returning caller; the agent asks whether the record is theirs before updating.
- **`last_name` filtering is an exact, case-insensitive match**, and the list endpoint has no pagination.
- **No schema migrations.** Tables are created at startup; a schema change would need a migration tool such as Alembic.
- **Cold starts.** The first request after a quiet period is slower on serverless hosting, which can add a short pause to the first tool call of a call.
- **Spanish** is supported by the prompt and the multilingual transcriber but has had less testing than English.
- **Web test calls have no caller number**, so `caller_number` in the call log is filled only for real phone calls.

## Next steps

- Appointment scheduling after registration (a `book_appointment` tool over mock slots).
- Authentication for the API and dashboard, and rate limiting.
- Confirm the details by text message after the call, so the caller can catch a misspelling.
- Pagination and partial-match search on the list endpoint.
- Alembic migrations.
- Automated conversation tests that replay scripted callers against the agent.
- Editing and deleting patients from the dashboard.
