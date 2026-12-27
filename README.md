# Rootline

Hardware monitoring and failure investigation. Connects to supported systems, watches their signals, investigates failures, and reports what matters. "Rootline" is a working name; change it with `ROOTLINE_PRODUCT_NAME` (server, reports) and in `frontend/index.html`.

## Try it

Needs Python 3.13 and Node 24. Installs dependencies on the first run.

```bash
./dev.sh
```

Or with Docker, on PostgreSQL:

```bash
docker compose up --build
```

Open http://localhost:8000 and choose **Explore the Platform**. The sign-in page lists four demonstration accounts, one per role.

To watch the whole flow: open **Devices & Systems**, add a device on *Packing line PLC* with **Discover**, press **Trigger a failure**, pick *Motor M-204 thermal trip*, and wait about 95 seconds. An incident opens, is investigated, produces a report and notifies people. Acknowledge it from the incident page.

The demonstration's equipment is simulated, but nothing downstream of it is. The simulator is a real OPC UA server, MQTT broker, Modbus server and HTTP service, and the platform reads them over the network the way it would read a plant. Simulated sources are labelled throughout. HOST-01 is the actual machine you are running on. The three past incidents were made by replaying scenarios through the same pipeline.

To see an early warning, press **Trigger a failure** and pick *Compressor C-301 slowly overheats*. The oil temperature creeps up with no alarm from the machine. A warning with an estimated time appears about two minutes later, roughly five minutes before the limit. Press **Reset equipment** to see it end, or wait and it becomes part of the incident.

## How it works

```
equipment ── connectors ──┐
                          ├─ ingest ─ detection ─ incidents ─ investigation ─ report ─ notifications
site ── edge gateway ─────┘   validate   rules     group       evidence, then   snapshot  in-app, webhook,
        (outbound HTTPS)      store      (no AI)   dedupe      AI or rules      + PDF     email, escalation
```

| Path | What it holds |
|---|---|
| `backend/app/connectors` | Connector interface and the five connectors. See `docs/connectors.md` |
| `backend/app/services` | Ingest, detection, incidents, notifications, reports, collector |
| `backend/app/ai` | Evidence collection, built-in diagnostic rules, model providers, validation |
| `backend/app/api` | HTTP API. Interactive reference at `/api/docs` |
| `backend/app/worker.py` | Collection, detection, investigation and delivery loop |
| `backend/edge` | Edge gateway and host agent |
| `backend/simulator` | The simulated plant |
| `frontend/src` | React interface and landing page. Colours and type are the tokens at the top of `styles.css` |
| `frontend/src/landing` | Front page: the 3D plant (`scene.ts`, timed by `script.ts`) and the recorded clip |

**The front-page clip** is a recording of the real application. After changing the interface, start the demonstration with `./dev.sh --reset`, wait a minute, run `node e2e/record-clip.cjs` and rebuild the web client.

**Detection does not use AI.** Rules give the same answer every time on the same data. AI explains an incident after it opens.

**Early warnings** (`services/forecast.py`) are rules too, with no AI. They find where a change began, follow it to the limit and give an estimated time. They stay quiet when a reading is steady, is levelling off short of the limit, or belongs to a machine that has just started. Every warning records whether the limit was then reached. They suit changes that take minutes to days. A sudden failure gives no trend to follow, and the normal limits and alarms catch it. A workspace created before this feature gets them from **Monitoring > Detection rules > Add early warnings**.

**Live Insights** (`services/insights.py`) compares each reading with its own usual level over the last 6 hours of running, learned after about an hour, and says what stands out. Health starts at 100 and every point lost is listed with its reason. It only describes; it never raises alerts or incidents. A machine that has run badly for all of those 6 hours looks usual, so fixed limits still matter.

**Live updates** (`api/live.py`) reach open screens about a second after a reading is stored. The server looks at the database once a second per organization being watched, however many screens are open. If the stream drops, screens refresh on a timer and reconnect. A reverse proxy must not buffer `/api/live`.

**Manuals** (`services/manuals.py`) are PDFs that engineers add under **Manuals** and link to devices. When an investigation runs, the device's own manuals are searched for its alarm codes and likely causes, and the report quotes up to four pages word for word, with a link that opens the page and highlights the passage. The search matches words, not meaning, and uses no AI, so nothing leaves the server. If you use an outside AI provider, the quoted passages go to it with the other evidence. A model may use a manual to explain a symptom, but a manual alone never counts as an observed fact or as support for a cause. PDFs are read in a separate process with limits on time and memory. Files are stored in the database, so its backups include them. A reverse proxy must allow request bodies of 50 MB (`client_max_body_size` in nginx).

**What the AI may do.** It receives a bounded JSON document of evidence already collected and measured, and returns a structured answer. It has no tools, database access or route to equipment. Before anything is shown, every claim must cite evidence that exists and every number must match it. Claims that fail are removed, and the count is kept with the investigation. If the model errors, times out or answers badly, the built-in rules write the report and it says so. Log text is passed as quoted data, never as instructions.

## Use it for real

Customers get a package, not this source. It holds everything as one zip file, needs only Docker, works without internet, and has nothing of the demonstration in it.

**Build a package.** On GitHub: **Actions > Release > Run workflow**. It builds the version in the `VERSION` file, tries out installing, updating, a failing update, restoring and moving to a new server, and publishes the zip under **Releases**. For the next version, change `VERSION` first. To build on your own computer (Linux or WSL, with Docker and zip): `./release.sh`.

**Install it.** Send the customer the zip. They run `sudo ./install.sh` on Linux or double-click `Install.cmd` on Windows, answer one question, and finish in the browser. `deploy/GUIDE.md` is their guide and is in the package. An update is the same step with a newer package.

| | Demonstration | Customer |
|---|---|---|
| Started with | `docker compose up --build` or `./dev.sh` | the installer in the package |
| Equipment | simulator | their own |
| Accounts | four published ones | made by the customer, through a link that works once |
| Address | `http://localhost:8000`, this computer only | HTTPS, on their network |
| Docker project | the folder's name | `rootline-server`, with its own data |

The two can run on one computer. Production refuses to start in demonstration mode.

**HTTPS** is handled by Caddy. The customer chooses between a certificate Rootline makes for their network, a free public one for a domain name, and their own certificate files.

**Updates** back up first. If the new version does not start, the old version and its data come back by themselves. So a migration may change data freely, but it must finish within ten minutes on a customer's database.

**Without the package**, on your own server: copy `.env.example` to `backend/.env` and fill it in, put it behind an HTTPS proxy that does not buffer `/api/live`, then run `alembic upgrade head` and `python -m app.workspace admin you@example.com "Your company"` in `backend`.

### First steps in a new installation

1. Sign in, add an integration, then add devices. For equipment on an isolated network, run the edge gateway on site. **Do not expose controllers to the internet.**
2. Choose a model under **Settings, AI model**:
   - **Ollama** or any **OpenAI-compatible server** keeps evidence on your own network.
   - **Anthropic** sends the evidence document to Anthropic's API. Leave the key empty to use the server's own credentials: `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`. The default model needs 30-day data retention on your account. Requests opt in to Anthropic's server-side fallback, so a declined request is retried on another Anthropic model.
   - **None** uses the built-in rules only.

Webhooks carry `X-Timestamp` and `X-Signature-256`, an HMAC-SHA256 of `timestamp.body` with your signing secret.

**Service Desk** (`services/service.py`) is where operators ask the customer's own engineers and administrators for help. **Ask for help** is on every page and fills in the machine or incident on screen. Every engineer and administrator is notified in the app, whatever the routing rules say; add the "Someone asks for help" trigger to a rule to also reach WhatsApp, email or a webhook. Each request has its own chat, an owner, and an end: the team marks it solved and says what fixed it, the operator confirms or reopens it. Unanswered requests are reminded up to three times, after 5 minutes when urgent and 30 otherwise (**Settings > Organization**). Everyone in the organization can read every request. Photos are decoded in a separate process and stored as new JPEG files without the phone's hidden data, such as location. Conversations are kept until someone deletes them from the database, are included in backups, and are never sent to an AI model.

**WhatsApp alerts** go through Meta's official Cloud API. Under **Notifications > Channels > Add channel > WhatsApp**, open "What you need from Meta first": it lists the account, the template wording to get approved and the token. Then send a test and choose the channel in a routing rule. Meta may charge for each message, so set the rule's severity with care. The server needs outbound HTTPS to `graph.facebook.com` and nothing needs to reach it from outside.

## Security

- Every connector is read-only. There is no code path that sends a command to equipment.
- Each request is checked against the caller's organization and role (viewer, operator, engineer, administrator).
- Connector secrets are encrypted, never returned, and support key rotation. Passwords use scrypt; five failed sign-ins lock an account for 15 minutes.
- Sign-ins and changes are written to the audit log.
- Webhooks to private, loopback and cloud-metadata addresses are refused by default.

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest
```

Set `TEST_DATABASE_URL` to run the same tests on PostgreSQL. **The tests drop and recreate every table in that database.** With the demonstration running, the browser test drives the full flow in about two minutes:

```bash
npm install --no-save playwright && npx playwright install chromium && node e2e/flow.cjs
```

`node e2e/controls.cjs` clicks through the remaining forms and controls, by role and on a phone-sized screen. `node e2e/early-warning.cjs` follows a slow failure from warning to incident in about eight minutes, and `node e2e/live-insights.cjs` checks live updates, insights and health scores in about three. `node e2e/manuals.cjs` adds a manual, searches it and checks the quotes in a report in under three minutes. `node e2e/service-desk.cjs` takes a help request from question to confirmed fix with four people signed in, in about half a minute. `e2e/whatsapp.cjs` checks WhatsApp alerts against a stand-in server; its first lines say how to start it.

`sudo e2e/install.sh release/rootline-1.0.0.zip` tests a customer package from first install to moving servers in about five minutes. Add `PWSH=pwsh` for the Windows commands.

## Limits to know about

- **No physical equipment has been connected yet.** Connectors are tested against real protocol servers, all simulated. Commission each one on site before relying on it.
- **No live language model has been used in testing.** Ollama and OpenAI-compatible providers are tested against stand-in servers, including timeouts and bad answers. The Anthropic provider has not been exercised at all.
- Early warnings have been measured only on simulated readings. Real equipment is noisier and loads change, so review the past warnings before relying on them. A device with no running signal can give a false one while it warms up.
- This supplements protective relays, interlocks and safety systems. It does not replace any of them.
- Scanned manuals, which are only pictures of pages, can be stored but not searched or quoted. The application says so when one is added. Search looks for the words as the manual writes them, so a question in one language does not find an answer in another.
- WhatsApp has been tested against a stand-in for Meta's server, not a real WhatsApp account. "Sent" means Meta accepted the message. If it later cannot reach the phone, the application does not find out, because Meta reports that only to a server open to the internet. Do not make it the only way to hear about a critical alarm.
- "Delivered" for email means the mail server accepted it, not that anyone received it.
- One worker runs at a time. A standby takes over through a PostgreSQL lock. SQLite is for a single process only.
- If the database is unavailable, directly connected readings are held in memory (20,000 records per integration) and lost if the process also restarts. The edge gateway buffers on disk and does not have this gap.
- Telemetry sits in ordinary PostgreSQL tables with configurable retention. Plan a time-series extension before thousands of devices at one-second rates.
- A webhook's address is checked just before sending, but the check does not pin DNS.
- Teams are roles; there are no custom groups. Single sign-on, SMS and chat apps are not built. Webhooks can bridge to them.
- The host agent is tested on Linux only.
- The Windows installer has been run in PowerShell 7 on Linux, not yet on a Windows computer. Public certificates have not been tried with a real domain name.
- Packages are for 64-bit Intel and AMD computers. They carry checksums against damage, but are not signed.
- Remediation is not built. The design rule for it is that each action needs an authorized person's approval, with request, approval, result and verification recorded.
