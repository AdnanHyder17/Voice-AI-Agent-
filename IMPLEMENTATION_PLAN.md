# Voice AI patient registration agent: implementation plan

As of 1 January 2027. No application code is written yet.

> **Hosting change, 1 January 2027.** Railway paused deploys on free and trial plans, so production now runs on Render's free tier with a free Neon Postgres database instead of Railway with SQLite on a volume. Local development and tests still use SQLite. Where sections below say "Railway" or "SQLite on a Railway volume", read "Render" and "Neon Postgres". Render's free service sleeps after 15 idle minutes, so a keep-awake ping is added once the URL exists.

## 1. Summary

The recommended build is a Vapi voice agent on a free US number, backed by one Python FastAPI service with SQLite on a Railway persistent volume.

- Vapi handles telephony, speech-to-text, text-to-speech and the LLM turn-taking.
- The FastAPI service owns validation, persistence, the REST API, the dashboard and the tool webhook the agent calls.

This stack fits the machine as it stands: Python 3.13 and git are installed, Node is not, and nothing in the plan needs Node.

Three things are needed from you before the build can go live:

- [ ] A Vapi account and its private API key (free, includes $5 of credit and one free US number)
- [ ] A Railway account connected to the GitHub repo (30-day trial with $5 of credit, no card needed)
- [ ] A decision on topping up Vapi by about $10, so credit does not run out while reviewers are calling

## 2. Deliverables and scoring

CareCloud asks for five things by email: the repository URL, a US phone number, the API base URL, testing notes, and a dashboard. The brief lists the dashboard as a bonus, but the email lists it as a deliverable, so this plan treats it as required.

The five scoring areas carry 20% each.

| Scoring area | What reviewers will do | What earns the marks here |
| --- | --- | --- |
| Working system | Call the number, register a patient, query the API, call again | Always-on hosting, a database on a persistent volume, a smoke test before submission |
| Conversational quality | Speak out of order, correct a spelling, interrupt | An LLM-led conversation with a documented prompt, spelling read-back, barge-in enabled |
| Technical architecture | Read the repo structure, schema and API | Four separated layers: voice webhook, service layer, repository, REST routes |
| Code quality and documentation | Read the README and the prompt | README with setup, architecture, trade-offs, next steps; the system prompt in the repo with comments |
| Edge cases and resilience | Give a future birth date, hang up mid-call, ask to start over | Server-side validation that returns field-level errors the agent speaks, a spoken fallback on save failure, a call log for dropped calls |

The brief states a simple system that works beats an ambitious one that crashes. Every bonus feature is therefore built only after the core call flow passes a real phone test.

## 3. Stack decision

| Layer | Choice | Why | Alternative considered |
| --- | --- | --- | --- |
| Telephony and voice | Vapi | One free US number with no payment method; inbound calls are all the brief needs. Built-in barge-in, a hang-up tool and an end-of-call report with transcript | Retell: comparable, but its numbers cost $2 a month. Twilio plus Deepgram: far more code for no extra marks |
| LLM | A fast model from Vapi's model list, billed through Vapi | No second provider account or key to manage. The exact model is picked at build time and tested for latency | Own Anthropic or OpenAI key attached to Vapi, if the hosted options are slow |
| Backend | Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2 | Python is already installed. Pydantic gives field-level validation errors the agent can speak back. FastAPI generates interactive API docs at `/docs` | Node and Express: would need Node installed first |
| Database | SQLite file on a Railway volume | The brief names SQLite as a smart shortcut. A volume survives restarts and redeploys. The connection string comes from `DATABASE_URL`, so Postgres is a one-line swap | Railway Postgres: a second service to run for no scoring gain |
| Hosting | Railway | Services stay awake, so the first tool call of a review call is not a cold start. Deploys from GitHub without a CLI | Render free tier: no persistent disk and services sleep when idle. ngrok: dies when the laptop sleeps |
| Dashboard | One server-rendered HTML page served by FastAPI at `/dashboard` | No build step, no second deployment | React app: unnecessary |
| Tests | pytest with FastAPI's test client | Covers the API bonus cheaply and protects the validators | |

Vapi pricing is $0.05 a minute for hosting plus model and voice usage at published rates. The $5 starting credit therefore covers roughly 30 to 50 minutes of calls; that figure is my estimate and depends on the model and voice chosen.

## 4. Architecture

```mermaid
flowchart TD
    Caller["Caller (any phone)"] <-->|call| Vapi["Vapi<br/>free US number, speech, LLM<br/>runs the prompt and the tools"]
    Reviewer["Reviewer or browser<br/>curl, /docs, /dashboard"]

    subgraph Service["FastAPI service on Railway"]
        Webhook["Voice webhook<br/>POST /vapi/webhook<br/>checks the secret, runs tools"]
        Rest["REST API and dashboard<br/>/patients, /dashboard, /docs"]
        Svc["Service layer<br/>one set of validators and patient operations"]
        Repo["Repository<br/>SQLAlchemy models: patients, call_logs"]
        Webhook --> Svc
        Rest --> Svc
        Svc --> Repo
    end

    Vapi -->|tool calls, call report| Webhook
    Reviewer -->|HTTPS| Rest
    Repo --> DB[("SQLite on a Railway volume<br/>survives restarts and redeploys")]
```

The voice webhook and the REST routes are two thin entry points over one service layer, so a patient saved by phone and a patient created by `POST /patients` pass through the same validators and the same write path. Vapi never touches the database; it only calls the webhook.

### Repo layout

```text
app/
  main.py              app factory, error handlers, router wiring
  config.py            settings read from the environment
  db.py                engine and session
  models.py            SQLAlchemy tables and constraints
  schemas.py           Pydantic models and field validators
  repository.py        queries, soft-delete filtering
  services/patients.py create, update, lookup, delete
  api/patients.py      the five REST endpoints
  api/dashboard.py     HTML dashboard
  voice/webhook.py     Vapi message routing and secret check
  voice/tools.py       tool handlers and tool schemas
  voice/prompt.md      the system prompt, commented
  templates/           dashboard HTML
scripts/
  provision_vapi.py    creates the assistant, tools and number
tests/                 validators, API, webhook
README.md  requirements.txt  .env.example  railway.json
```

## 5. Data model and validation

One `patients` table holds the brief's 19 fields plus `deleted_at` for soft delete; a second `call_logs` table holds one row per call. Validation lives in one Pydantic schema module that both the REST routes and the voice tools call, so the two entry points cannot disagree.

| Field | Stored as | Rule enforced | Normalisation before validating |
| --- | --- | --- | --- |
| `patient_id` | Text UUID, primary key | Generated server-side | |
| `first_name`, `last_name` | Text, not null | 1 to 50 characters; letters, hyphens, apostrophes | Trim, collapse spaces |
| `date_of_birth` | Date, not null | Real calendar date, not in the future, not before 1900 | Accepts `MM/DD/YYYY` and ISO; API returns `MM/DD/YYYY` |
| `sex` | Text with a check constraint | Male, Female, Other, Decline to Answer | Case-insensitive match |
| `phone_number`, `emergency_contact_phone` | Text, 10 digits | Exactly 10 digits, valid US area code shape | Strip punctuation and a leading `+1` |
| `email` | Text, nullable | Valid email format | Lower-case |
| `address_line_1` | Text, not null | 1 to 200 characters | Trim |
| `address_line_2` | Text, nullable | Up to 100 characters | Trim |
| `city` | Text, not null | 1 to 100 characters | Trim |
| `state` | Text, 2 characters, check constraint | One of the 50 states, DC and territories | Upper-case; full state names map to the code |
| `zip_code` | Text | `12345` or `12345-6789` | |
| `insurance_provider` | Text, nullable | Up to 100 characters | |
| `insurance_member_id` | Text, nullable | Alphanumeric, up to 50 characters | Strip spaces and dashes |
| `preferred_language` | Text, default `English` | | |
| `emergency_contact_name` | Text, nullable | Up to 100 characters | |
| `created_at`, `updated_at` | Timestamp, UTC | Set on insert; `updated_at` refreshed on every update | |
| `deleted_at` | Timestamp, nullable | Set by DELETE; every read filters it out | |

Notes:

- The 1900 lower bound on birth dates is an addition to the brief; it catches speech-to-text errors such as a year heard as 1095.
- Constraints are declared twice on purpose: in Pydantic for readable error messages, and as `NOT NULL` and `CHECK` constraints in the table so the database rejects bad rows even if the application layer is bypassed.
- `phone_number` is indexed because the duplicate check looks patients up by it.
- `call_logs` columns: `call_id`, `patient_id` (nullable foreign key), `caller_number`, `started_at`, `ended_at`, `ended_reason`, `transcript`, `summary`, `outcome` (registered, updated, abandoned, failed).
- Two seed patients with obviously fake data are inserted on first start if the table is empty.

## 6. REST API

Every response uses the envelope `{ "data": ..., "error": ... }`, including validation failures and unknown routes.

| Method | Path | Success | Failure cases |
| --- | --- | --- | --- |
| GET | `/patients` | 200 with a list; filters `last_name` (case-insensitive), `date_of_birth`, `phone_number` | 400 for a malformed filter value |
| GET | `/patients/{id}` | 200 | 400 if the id is not a UUID, 404 if missing or soft-deleted |
| POST | `/patients` | 201 with the created record and `patient_id` | 400 for malformed JSON, 422 for validation errors |
| PUT | `/patients/{id}` | 200; only the fields sent are changed | 400, 404, 422 |
| DELETE | `/patients/{id}` | 200 with the record and its `deleted_at` | 400, 404 |

Supporting routes, outside the brief's list:

| Path | Purpose |
| --- | --- |
| `GET /health` | Liveness check for Railway and the pre-submission smoke test |
| `GET /docs` | Interactive OpenAPI page, generated by FastAPI |
| `GET /dashboard` | Patient table with search and each patient's call history |
| `GET /patients/{id}/calls` | Call transcripts linked to a patient |
| `POST /vapi/webhook` | Tool calls and the end-of-call report from Vapi |

An error body lists each failing field by name:

```json
{
  "data": null,
  "error": {
    "code": "validation_error",
    "message": "One or more fields are invalid.",
    "fields": { "date_of_birth": "Date of birth cannot be in the future." }
  }
}
```

Unknown fields in a request body are rejected, string lengths are capped, and all queries go through SQLAlchemy parameters, which covers the brief's input sanitisation line. An unhandled exception returns a 500 in the same envelope and logs the stack trace.

The patient endpoints are left open because reviewers need to query them without credentials. The webhook is the only protected route; it checks a shared secret that Vapi sends in a header. The README will state this trade-off.

## 7. Voice agent design

The LLM leads the conversation and the server is the only judge of what is valid and what is saved.

### Tools

| Tool | When the agent calls it | What the server returns |
| --- | --- | --- |
| `lookup_patient` | As soon as the caller gives a phone number | "No record", or the existing patient's name and id |
| `validate_patient` | Before the read-back, with everything collected so far | "All valid", or a sentence per failing field |
| `save_patient` | Only after the caller says the read-back is correct; carries `patient_id` when updating | "Saved" with the first name, or a plain failure sentence |
| `book_appointment` | Bonus: after a successful save, if the caller wants one | A confirmed slot from mock availability |
| Hang Up (Vapi built-in) | After the closing line | Ends the call |

Vapi posts tool calls to one webhook as a `tool-calls` message and expects HTTP 200 with `{"results": [{"toolCallId": "...", "result": "..."}]}`, where the result is a single-line string. Any other status is ignored and the agent hears "no result". The webhook therefore always answers 200 and puts failures in the result text, written as a sentence the agent can say.

### Conversation flow

1. Greet, say what the call is for, ask for the caller's name.
2. Collect required fields in a natural order: name, date of birth, sex, phone, address. Accept several fields in one answer and skip what is already known.
3. Look up the phone number. If a record exists, offer to update it instead of creating a new one.
4. Ask for email, then make one offer for insurance, emergency contact and preferred language.
5. Validate on the server; re-ask only the fields that failed.
6. Read everything back in two or three short chunks and ask for confirmation or corrections.
7. Save, say "You're all set" with the first name, offer an appointment if that bonus is built, then hang up.

### Prompt principles

The system prompt will live in the repo as `app/voice/prompt.md`, with a comment above each section explaining why it exists.

- **Role and tone.** A warm intake coordinator; one question per turn; sentences short enough to be interrupted.
- **Speaking rules.** Phone numbers read back digit by digit in groups, dates in words, names spelled back letter by letter when the caller spelled them or the name is uncommon. Never read out ids.
- **Listening rules.** Spoken input arrives as imperfect text: "at gmail dot com", "oh" for zero, "double five". Ask for a spelling when unsure instead of guessing.
- **Field rules.** The same rules the server enforces, with today's date injected so a future birth date is caught in the same turn.
- **Corrections and restarts.** A correction changes that one field and the conversation resumes where it was. "Start over" clears everything after one confirmation.
- **Save discipline.** Never say information is saved until `save_patient` returns success. Never call it before an explicit yes.
- **Failure lines.** What to say when a tool fails, when the caller is silent, and when the caller asks for something outside registration.
- **Language.** If the caller speaks Spanish, continue in Spanish and store `preferred_language` as Spanish.

### Assistant configuration

The assistant, its tools and the phone number are created by `scripts/provision_vapi.py`, which reads the prompt file and the tool schemas from the repo and calls the Vapi API. A reviewer can see the whole agent in code, and a fresh Vapi account can be set up with one command.

Settings the script applies: a fixed first message, a spoken filler while tools run ("One moment while I save that"), a silence timeout, a 10-minute call cap, a call summary, and delivery of `tool-calls` and `end-of-call-report` messages to the webhook.

## 8. Edge cases and resilience

| Situation | Behaviour |
| --- | --- |
| Invalid date of birth (future, 30 February, year 1095) | The prompt catches it in the same turn using today's date; the server rejects it again at validation. The agent re-asks for the date only |
| Phone number with too few digits | The agent says how many digits it heard and asks for the full 10-digit number |
| Spelling correction ("D-A-V-I-S, not D-A-V-I-E-S") | The agent replaces that field, spells it back once, and continues from where it was |
| Out-of-order or multi-field answers | The agent records everything given and asks only for what is still missing |
| Caller interrupts | Vapi's barge-in stops the agent's speech; short sentences keep interruptions cheap |
| "Start over" | The agent confirms once, discards the collected fields, and begins again at the name |
| Database write fails | `save_patient` returns a failure sentence. The agent apologises, retries once, and if that fails says the details could not be saved and asks the caller to call back. No silence, no false "all set" |
| Backend unreachable or slow | Vapi waits 20 seconds by default for a tool response. The tool is configured with a spoken fallback for a failed request |
| Call drops mid-registration | Nothing partial is written to `patients`. Vapi's end-of-call report still arrives, and the call is logged with outcome `abandoned` and its transcript |
| Same phone number registers twice | `lookup_patient` finds the record and the agent offers an update; `save_patient` with a `patient_id` updates instead of inserting |
| Caller declines an optional field | Stored as null; the agent does not ask again |
| Duplicate or replayed webhook | Saves are keyed by call id, so a repeated `save_patient` for the same call returns the first result instead of inserting twice |
| Forged webhook request | Rejected unless the shared-secret header matches |

Every tool call is logged to stdout as one JSON line with the call id, tool name, arguments and result. The final saved payload is logged in full, which meets the brief's observability line. The logs are readable in the Railway dashboard.

## 9. Bonus features

| Bonus | In scope | Cost | How |
| --- | --- | --- | --- |
| Dashboard | Yes, required by the email | Low | One HTML page at `/dashboard` reading the same API |
| Duplicate detection | Yes | Low | `lookup_patient` by phone, then update through `save_patient` |
| Automated tests | Yes | Low | pytest for validators, the five endpoints and the webhook's tool handlers |
| Call transcript | Yes | Low | Vapi's end-of-call report stored in `call_logs`, linked to the patient |
| Spanish support | If time allows | Medium | Prompt rule plus a multilingual transcriber and voice; needs a real test call in Spanish before it is claimed in the README |
| Appointment scheduling | If time allows | Medium | `book_appointment` tool over mock slots and an `appointments` table |

Anything not built is listed under Next Steps in the README, as the brief asks.

## 10. Environment

The local machine is ready to build on; the only gaps are the two cloud accounts and their keys.

| Item | State | Action |
| --- | --- | --- |
| Git 2.56 | Installed; identity configured | None |
| GitHub repo `AdnanHyder17/Voice-AI-Agent-` | Reachable; holds one initial commit with a README | Local folder is initialised on `main` and tracks it. Nothing pushed yet |
| Python 3.13.14 | Installed (3.15 is also present; 3.13 is used for library compatibility) | Virtual environment created at `.venv` |
| Python packages | FastAPI 0.170, SQLAlchemy 2.1, Pydantic 2.14, uvicorn, httpx, pytest installed in `.venv` | None |
| SQLite 3.50 | Bundled with Python | None |
| `.gitignore`, `.env.example`, `requirements.txt` | Created, not yet committed | Committed with the first code push |
| Node, npm | Not installed | Not needed |
| Docker | Not installed | Not needed; Railway builds from `requirements.txt` |
| GitHub CLI, Railway CLI | Not installed | Not needed; git pushes over HTTPS and Railway deploys from the GitHub repo |
| ngrok or another tunnel | Not installed | Optional. Only useful for testing the webhook before the first deploy |
| Vapi account and private API key | Missing | You create the account at vapi.ai and put the key in `.env` as `VAPI_API_KEY` |
| Railway account | Missing | You sign up with GitHub at railway.com and authorise the repo |

Environment variables the service reads:

| Variable | Purpose | Where it is set |
| --- | --- | --- |
| `DATABASE_URL` | SQLite path; `sqlite:////data/patients.db` in production | `.env` locally, Railway variables in production |
| `PUBLIC_BASE_URL` | The Railway URL, used when registering the webhook with Vapi | Both |
| `VAPI_API_KEY` | Used only by the provisioning script | `.env` locally; never deployed |
| `VAPI_WEBHOOK_SECRET` | Shared secret checked on every webhook request | Both, and in the Vapi credential |
| `LOG_LEVEL`, `SEED_DATA` | Logging verbosity; whether to insert seed patients | Both |

No key is written into source code; `.env` is ignored by git.

## 11. Build order

Each step ends with something testable.

1. **Data layer.** Models, schemas, validators, repository, seed data. Done when the validator tests pass.
2. **REST API.** Five endpoints, envelope, error handlers. Done when the API tests pass locally.
3. **Deploy.** Push to GitHub, connect Railway, attach the volume at `/data`, set environment variables. Done when `/health` and `/patients` answer on the public URL and data survives a redeploy.
4. **Voice webhook.** Tool handlers over the same service layer, secret check, call logging. Done when recorded sample payloads pass in tests.
5. **Vapi provisioning.** Prompt file, tool schemas, provisioning script, phone number. Done when a call reaches the agent.
6. **Call testing and prompt tuning.** At least five scripted calls: happy path, correction, invalid date, start over, returning caller. This step gets the most time because it carries the conversational-quality score.
7. **Dashboard and transcripts.** Patient table, call history.
8. **README.** Setup, architecture, stack reasons, environment variables, limitations, next steps, phone number and URLs.
9. **Optional bonuses.** Spanish, appointments.
10. **Final check.** One full call from a phone, then a query of the API and the dashboard, then the submission email.

Steps 1 to 5 need no decisions from you beyond the two accounts. Step 6 needs you on the phone, since the agent cannot be judged without hearing it.

## 12. Risks and open decisions

The largest risk is the number not answering when CareCloud calls. It has two causes: Vapi credit running out, and the Railway trial ending.

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| Vapi's $5 credit is used up by testing before the review | High | Add about $10 of credit before submitting; cap calls at 10 minutes |
| Railway trial credit expires after 30 days, and trial volumes are deleted 30 days after that | Certain if the review runs past a month | Move to the $5 Hobby plan if the review has not happened within three weeks |
| An unverified Railway trial account has restricted outbound networking | Low impact | The service only receives requests; nothing in the call path makes outbound calls |
| Redeploying a service with a volume causes brief downtime | Low | No deploys after submission |
| Speech-to-text mishears names, emails and member ids | High | Spell-back rules in the prompt; the read-back step; email is optional |
| The chosen LLM responds slowly and the agent feels laggy | Medium | Compare two models on real calls in step 6 and keep the faster one |
| Vapi's payload differs from its documentation for phone calls | Medium | Log the first real webhook body in full and adjust the parser before tuning the prompt |

Facts still to confirm during the build, because the documentation did not settle them:

- Whether the caller's number is present in the `tool-calls` payload for phone calls. The documented example is a web call and omits it. If present, the agent can recognise a returning caller before asking for a number.
- Whether model and voice usage are billed from Vapi credit without a separate provider key. The pricing page implies it but does not say so outright.

Decisions for you:

- [ ] Approve the stack: Vapi, FastAPI, SQLite on a Railway volume
- [ ] Top up Vapi credit, or accept the risk of it running out
- [ ] Clinic name the agent uses in its greeting (default: a made-up name such as "Riverside Family Clinic", so the agent does not claim to be CareCloud)
- [ ] Keep the repo public, or make it private and invite the reviewers

## Sources

Pages read on 1 January 2027:

- [Vapi custom tools](https://docs.vapi.ai/tools/custom-tools): webhook request and response format
- [Vapi server events](https://docs.vapi.ai/server-url/events): 20-second default timeout
- [Vapi end-of-call report](https://docs.vapi.ai/server-url/end-of-call-report): transcript, ended reason, caller number
- [Vapi server authentication](https://docs.vapi.ai/server-url/server-authentication): shared-secret and bearer credentials
- [Vapi hang-up tool](https://docs.vapi.ai/tools/hang-up): ending the call from the model
- [Vapi free telephony](https://docs.vapi.ai/free-telephony): one free US number, inbound only
- [Vapi pricing](https://vapi.ai/pricing): $5 credit, $0.05 a minute hosting
- [Railway plans](https://docs.railway.com/pricing/plans) and [free plan](https://docs.railway.com/pricing/free-plan): trial credit and limits
- [Railway volumes](https://docs.railway.com/volumes/reference): one volume per service, redeploy downtime
