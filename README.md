# KYC Assistant AI

An AI assistant that onboards bank customers: it reads an uploaded ID with OCR, collects the missing details in a chat, runs the KYC checks, and routes risky cases to a human reviewer. **LLM extracts and explains. Plain, tested code decides. Humans own high-risk outcomes.**

**Live demo:** https://YOUR-SERVICE.onrender.com/ui/chat.html (free host: the first load after idle takes about a minute)
Synthetic data only. The page has a built-in fake-document generator, so nobody needs to upload a real ID.

## Screenshots

**Customer chat.** The assistant reads the ID, collects the missing details and asks for confirmation before submitting. The right-hand panel generates fake test documents to drag in.

![Customer chat](docs/screenshots/01-customer-chat.png)

**Test document generator.** Pick what the document should test (expired, under 18, missing fields, name on a test watchlist, and more), generate a fresh fake customer, and drag it into the chat. No real ID is ever needed.

<img src="docs/screenshots/02-test-document-generator.png" alt="Test document generator" width="420">

**All cases (staff view).** Every submission, whether it was decided automatically or by a person.

![All cases](docs/screenshots/03-staff-all-cases.png)

<img width="723" height="525" alt="image" src="https://github.com/user-attachments/assets/94707f38-3392-45bf-912d-3f538500c8a6" />


**Audit trail.** Append-only. Here an analyst's attempt to approve a high-risk case is refused (four-eyes rule) and a senior analyst's approval is accepted.

![Audit trail](docs/screenshots/05-audit-trail.png)

## What it does

| Customer side (chat) | Staff side (`/ui/`) |
|---|---|
| Upload an ID, answer a few questions, confirm, done | Review queue, All cases, decision form, audit trail |
| Sees only "under review" for every internal outcome (no tipping-off) | Sees the risk score, findings, watchlist hits and an AI summary |

Try it: open the chat, pick **Declared PEP** or **Name on the test watchlist** in the generator, drag the card into the chat, give the details, confirm. Then open the staff view, sign in as **Analyst**, try to approve (refused: four-eyes rule), then as **Senior analyst** (allowed).

## How it is built

- **Two LangGraph graphs.** The KYC workflow (extract, completeness, validate, screen, score, explain, route) uses checkpointing and `interrupt` for human review. The customer assistant is a bounded tool-calling agent.
- **Fail safe.** Unknown stays `null`, never guessed. A broken model response degrades to a template or a human handoff. Under-triage is treated as a safety failure in the evals.
- **Rules decide, the model never does.** Expiry, age, ID format, fuzzy sanctions screening with date-of-birth checks and an additive risk score are deterministic code.
- **Guardrails.** Prompt-injection scan on documents, PII masking before the model and in logs, output checks that block decision language and internal terms in customer replies.
- **Security.** JWT roles enforced by the API, least-privilege data views, append-only audit trail, strict CSP, upload validation (magic bytes, size and pixel caps), rate limits.
- **Free stack.** Groq LLM, RapidOCR (local), FastAPI, SQLite, vanilla JS. No paid service.

## Evaluation

`scripts/run_evals.py` runs a golden dataset (21 cases) with two gates: routing must match 100% (being less strict than expected fails), and field extraction must reach at least 95% overall and 100% on the ID number. `scripts/run_chat_evals.py` replays chat scenarios against the real model. `pytest` covers the rest (140+ tests, no network needed).

## Run it locally

```bash
uv sync
cp .env.example .env        # add your free Groq key and a long random JWT_SECRET
uv run uvicorn kyc_agent.api.main:app --reload
# open http://127.0.0.1:8000/ui/chat.html
uv run pytest
```

## Deploy for free (Render)

1. Push this repo to GitHub.
2. Render: **New + > Blueprint**, select the repo. It reads `render.yaml` and builds the `Dockerfile`.
3. Paste `GROQ_API_KEY` when asked. Done.

The free tier sleeps when idle and resets its disk on each restart, which suits a demo: no visitor data survives.

## Limitations (deliberate)

On the free demo host, the page's fake documents are sent to the server as text (they already exist as text), so they load instantly. Photos you upload yourself are read with real OCR, in a short-lived child process so a memory spike cannot take the site down. Demo mode lets any visitor sign in as a staff role, so **never enable `DEMO_MODE` in a real deployment**. Processing is synchronous and in-process; there is no queue. The help search is keyword-based, not a vector index. English only. Sanctions data is a small synthetic list. See the roadmap below.

## Roadmap

Transaction risk-monitoring agent with alert triage, a compliance policy copilot with cited retrieval (RAG), structured logging and metrics, tracing.

## License

MIT
