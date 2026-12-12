# Ask: questions about your tenant (issue #67)

**Status (12 Dec 2026):** backend built (build order steps 1 to 3: settings, engine, migration 0051, tools with
role tests, API with SSE and ownership tests; see "Setting up Ask" below). The Ask page, "Ask about this" buttons and
Settings card are a separate branch. The live check (step 6) is not done.

Plan agreed 12 Dec 2026. Ask lets a signed-in person ask questions in plain language ("Which groups owned by people
who have left still have guests?", "What changed in Power BI this week?") and get an answer built only from X-Ray's
own collected data, with links to the pages it used. The design is borrowed from a sibling project's Ask feature
(model settings, a bounded tool loop, streamed answers, saved conversations), adapted to X-Ray's roles and data.

## Decisions (maintainer, 12 Dec 2026)

| Topic | Decision |
|---|---|
| Model | A **Responses API** endpoint: Azure OpenAI or OpenAI. Endpoint, model (deployment), API key and reasoning effort entered in Settings; the key is Fernet-encrypted like the client secret and is write-only. |
| Who | **Every signed-in role.** Ask can only reach data through the same server-gated functions the pages use, so a person sees their own footprint, a manager their line, adoption and admin the organisation. |
| Privacy | **Off until an admin enables it.** Ask is hidden until an admin configures a model and turns Ask on; turning it on is the agreement to what is sent to the provider (explained next to the switch), and who did it and when is recorded. Concealed usage-report names stay concealed. Every question and answer is stored per user. |
| Retention | **90 days, editable** in Settings. Conversations are private to their owner and pruned by the existing retention step. |

This changes the stack rule "No Azure OpenAI / LLM dependency" to: a language model is an **optional** dependency,
used only by Ask, off by default, and the product works fully without it.

## What Ask can and can't do

- **Read-only.** Ask never calls Microsoft Graph, Power BI or Power Platform. It reads X-Ray's database through
  tools; it cannot run collectors, change Settings or write anything except its own conversations.
- **Grounded.** It answers from tool results only, says plainly when something isn't collected or isn't found, and
  cites the X-Ray pages it used as links (`[Name](/users/<id>)`, `/groups/<id>`, `/sites/<id>`, `/concerns?...`).
- **Bounded.** At most 8 tool rounds per question, tool output capped (about 6,000 characters each, rows capped
  per tool), the last 20 messages of history sent.
- **Role-safe by construction.** Each tool calls an existing route handler (or the same query function) with the
  caller's identity and roles, so the server's checks apply exactly as on the pages. No tool has its own data access
  path. A tool the caller's role can't use is not offered to the model at all.

## Architecture

### Settings and engine (`shared/ask_config.py`, `api/ask_engine.py`)
- `app_config` gains `ask_enabled`, `ask_consent_at`, `ask_consent_by`, `ask_base_url`, `ask_model`,
  `ask_reasoning_effort`, `ask_api_key_encrypted`, `ask_retention_days` (default 90).
- `test()` sends "Reply with the single word OK." and reports the time taken, as in the sibling project.
- `call_model(items, tools)`: one Responses API round (`POST {base_url}/responses`, `api-key` header for Azure,
  `Authorization: Bearer` for OpenAI), retry on 429/5xx with `Retry-After`, drop `reasoning` if the model rejects it.
  Monkeypatched in tests; no test ever calls a real model.
- `run_agent(system, history, question, tools, on_status)`: the loop. Each `function_call` runs a tool, its output
  goes back as `function_call_output`, and each step (tool, arguments, label, milliseconds) is stored.
- Token usage per call is recorded (`ask_usage`: day, user role, input, cached, output tokens) for a Settings card.

### Tools (`api/ask_tools.py`)
Each tool is a name, a description, a JSON schema, a status label ("Looking up groups…") and a function that calls
existing code with the caller's roles. First set:

| Tool | Backed by | Role |
|---|---|---|
| `search` (people, groups, Teams, sites, apps, workspaces, environments by name) | existing list routes with `q` | by list |
| `get_person` | User 360 + footprint | person (self), manager (line), adoption, admin |
| `get_group` / `get_team` | Group / Team 360 | adoption, admin |
| `get_site` | Site 360 | adoption, admin |
| `get_app` | App registration / service principal page | admin |
| `list_concerns` (by severity, check, area) | Concerns | admin (adoption: adoption checks) |
| `overview_metrics` | Overview and area overviews | adoption, admin |
| `my_team` | Users by manager / My team | manager, adoption, admin |
| `licences` | Licences (paid / free / trial) | adoption, admin |
| `trends` (metric, period) | Trends | adoption, admin |
| `activity` | Activity and adoption gaps | adoption, admin |
| `power_bi` / `power_platform` | their list routes | adoption, admin |
| `what_changed` (object type, days) | object change log | adoption, admin |
| `data_freshness` | Data freshness, Run history | everyone (admin: detail) |

Tools return compact JSON with ids, so the model can link to pages. New tools are added by registering one more
entry; the tool list is a single module.

### API (`api/routers/ask.py`)
- `GET /ask/status`: enabled, configured, and whether this user may use it.
- `GET/POST /ask/sessions`, `GET/PATCH/DELETE /ask/sessions/{id}`: owner only (admins can't read others').
- `POST /ask/sessions/{id}/messages`: stores the question, runs the agent in a worker thread, streams
  `session`, `user`, `status`, `message`, `error`, `done` as Server-Sent Events with a keep-alive.
- `POST /ask/sessions` accepts an optional `about` (`{"type": "user"|"group"|"site"|"app", "id": ...}`), which seeds
  the system prompt with that object's summary (the "Ask about this" button).
- Admin: `GET/PUT /admin/ask/config`, `POST /admin/ask/test`, `GET /admin/ask/usage`.

### Data (one migration)
- `ask_sessions` (id, user key, title, title_by, about_type, about_id, created_at, updated_at).
- `ask_messages` (id, session_id, role, content, steps JSON, created_at).
- `ask_usage` (day, role, calls, failed, input, cached, output tokens).
- Retention: `worker.retention` deletes sessions not updated for `ask_retention_days`.

### UI
- **Ask page** (`/ask`): conversation list (A–Z or recent, with search, rename and delete), the thread, streamed
  status lines, "What I looked at" steps under each answer, starter questions per role, and a footer saying what is
  sent to the model provider.
- **"Ask about this"** button on User 360, Group / Team 360, Site 360 and App pages.
- **Settings → Ask** (its own tab): endpoint, model, effort, key, Test, the on switch with the explanation, retention, and a usage
  card (calls and tokens by day).
- Menu entry under "At a glance", shown only when Ask is enabled and the user may use it.
- Demo mode: when demo data is loaded and no model is configured, Ask stays hidden (no fake answers).

## Build order
1. Settings, engine and migration, with tests (monkeypatched model).
2. Tools with role tests: each tool refuses or narrows exactly as its page does.
3. API with SSE and session ownership tests.
4. Ask page, "Ask about this" buttons, Settings card.
5. Docs: setup guide (creating an Azure OpenAI deployment), privacy notes, `docs/calculations.md` is unaffected.
6. Live check on the lab tenant with the maintainer's endpoint: a set of 20 reference questions per role, answers
   checked against the pages.

## Setting up Ask

Ask needs a model that speaks the OpenAI **Responses API**. Nothing is sent anywhere until an administrator has
entered a model and turned Ask on.

1. **Create a deployment.** In Azure AI Foundry (or the Azure OpenAI resource in the Azure portal), deploy a model that
   supports the Responses API and tool calling (for example a `gpt-5-mini` deployment). Note the deployment name and
   copy a key from the resource's *Keys and Endpoint* page. With OpenAI itself, create an API key instead.
2. **Endpoint.** Paste the full Responses API URL; it is stored as pasted. For Azure OpenAI that is
   `https://<resource>.openai.azure.com/openai/v1/responses` (or the `cognitiveservices.azure.com` form), or the
   older `…/openai/responses?api-version=…`; for OpenAI `https://api.openai.com/v1/responses`. A URL whose path
   doesn't end in `/responses` has it added; an Azure host with only `/openai` uses `/openai/v1/responses` (the
   un-versioned `/openai/responses` answers 404 without an `api-version`). The endpoint must be `https://`.
   X-Ray sends the key in the `api-key` header to `*.openai.azure.com` and `*.cognitiveservices.azure.com` hosts, and
   as `Authorization: Bearer` to any other host.
3. **Settings → Ask.** Enter the endpoint, the model (deployment name), the reasoning effort (blank = the model's
   default; it is dropped automatically if the model rejects it) and the API key, then **Test**: X-Ray sends
   "Reply with the single word OK." and reports how long it took.
4. **Turn it on** and choose how long conversations are kept (7 to 365 days, default 90). Turning it on is the
   agreement that questions, and the X-Ray data Ask looks up to answer them, are sent to the configured provider
   (the note beside the switch says so); X-Ray records who turned it on and when. Turning it off clears that.

The key is stored encrypted (`FERNET_KEY`) and never shown again. A saved key is only ever sent to the host it was
saved for: changing the endpoint's host needs the key to be entered again. Token use per day appears in Settings
(`GET /admin/ask/usage`).

### Privacy notes
- Ask reads only what the caller could open on the pages, through the same server checks; a person sees their own
  footprint, a manager their line, adoption and admin the organisation. Concealed usage-report names stay concealed.
- Questions, answers and the tools each answer used are stored per user and visible only to that user (administrators
  can't read other people's conversations). They are deleted after the retention period without an update.
- Token counts are kept per day and role, with no text.

### API as built
- `GET /ask/status`; `GET /ask/starters`; `GET/POST /ask/sessions`; `GET/PATCH/DELETE /ask/sessions/{id}`;
  `POST /ask/sessions/{id}/messages` (SSE: `session`, `user`, `status`, `message`, `error`, `done`, `: keep-alive`).
  Every route but `/ask/status` is 404 `Ask isn't available.` until Ask is turned on and configured, and
  404 for a conversation that isn't the caller's.
- `GET/PUT /admin/ask/config`, `POST /admin/ask/test`, `GET /admin/ask/usage?days=30` (admin only).
- Tables (migration 0051): `ask_sessions` (owner = Entra object ID, or `local:<username>`), `ask_messages` (steps
  keep their arguments server-side; the browser gets tool, label and milliseconds only), `ask_usage` (day, role).
- Tools as built: `admin` for `get_app` and `list_concerns` (the concerns routes are admin only, see
  `open-questions.md`); `what_changed` reuses the Overview's "Changed since last run".

## Out of scope for the first version
- File attachments, long-term memory, live Microsoft 365 search, writing or running anything.
- Other model APIs (Anthropic, Chat Completions, local models): the engine keeps the model call in one function so
  another adapter can be added later.
