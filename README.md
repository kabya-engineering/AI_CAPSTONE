# AI Customer Complaint & Case Processing System

**Project 1 — GenAI Workflow & Structured Output**
(IIT Patna USDC GenAI Development Program — Final Evaluation, Batch 2)

## Problem Statement

Support teams receive customer complaint documents in mixed formats (`.txt`,
`.pdf`, `.docx`) and must manually read each one, extract the key facts,
draft a customer-facing reply, and write an internal case summary for
management. This is slow, inconsistent, and does not scale with volume.

## Solution Overview

A batch-oriented GenAI workflow that watches a local `data/` folder and, for
every complaint document, automatically:

1. **Extracts structured case data** (customer, category, issue, resolution,
   escalation flag, etc.) into a validated Pydantic schema.
2. **Generates a professional customer response email** grounded strictly in
   the extracted data.
3. **Generates a concise internal case summary** for support management.
4. **Writes a consolidated `final_report.csv`** across all processed cases.

The three AI tasks are explicitly orchestrated (not one giant prompt): the
extraction step runs first, and the two generation steps then run
**concurrently** off its output. Multiple documents in a batch are also
processed concurrently.

```
Document → Structured Extraction
Document/Extracted Data → Customer Email        (run in parallel — both
Document/Extracted Data → Internal Case Summary   depend only on extraction)
```

## Architecture

```
data/*.txt .pdf .docx
        │
        ▼
 components/document_loader.py  ── LangChain document loaders (TextLoader /
        │            PyPDFLoader / Docx2txtLoader), skips unreadable files
        │            with a logged warning (never aborts the batch)
        ▼
 components/llm_client.py  ── pluggable provider: openai/gemini/anthropic
        │            (LangChain chat model wrappers). mock (offline,
        │            regex-based) is currently commented out -- see the file
        ▼
 pipeline/workflow.py  ── per document:
        │            1) pipeline/extraction.py        -> ComplaintExtraction (Pydantic)
        │            2) pipeline/email_generator.py    -> customer email   ┐ RunnableParallel
        │            3) pipeline/summary_generator.py  -> case summary     ┘ (LangChain)
        │         batch of documents processed concurrently (ThreadPoolExecutor);
        │         tqdm shows live progress, one tick per DOCUMENT fully processed
        ▼
 pipeline/report.py  ── writes per-case JSON/emails/summaries + final_report.csv
        ▼
output/
 ├── structured_data/*.json
 ├── customer_emails/*.txt
 ├── case_summaries/*.txt
 └── final_report.csv
```

## Technology Stack

| Concern                  | Choice                                   |
|---------------------------|------------------------------------------|
| Language                 | Python 3.12                              |
| Structured output         | Pydantic v2                              |
| Document parsing          | LangChain document loaders — `TextLoader`, `PyPDFLoader` (`pypdf`), `Docx2txtLoader` (`docx2txt`) |
| LLM integration           | LangChain chat model wrappers — `ChatOpenAI` / `ChatGoogleGenerativeAI` / `ChatAnthropic` with `.with_structured_output(...)` — all optional |
| Offline fallback          | Deterministic rule-based `MockLLMProvider` — **currently commented out** in `src/components/llm_client.py` (uncomment the class + its `_PROVIDER_REGISTRY` entry to restore zero-cost/no-API-key testing) |
| Concurrency               | `ThreadPoolExecutor` (batch-level, across documents) + LangChain `RunnableParallel` (per-document email/summary fan-out) |
| Progress reporting        | `tqdm` — one tick per document fully processed (clean 20%-step bar for a 5-doc batch), ticked only from the main thread so no locking is needed |
| Config                    | Secrets via `python-dotenv` + `.env`; everything else via `src/config/config.json` |
| Logging                   | Standard library `logging` → console + `logs/app.log` |

## Project Structure

```
project1_complaint_processing/
├── data/                    # input complaint documents (sample data included)
├── output/
│   ├── structured_data/     # one JSON per case
│   ├── customer_emails/     # one .txt per case
│   ├── case_summaries/      # one .txt per case
│   └── final_report.csv     # consolidated view of every processed case
├── logs/
│   └── app.log
├── src/
│   ├── config/
│   │   ├── settings.py      # loads config.json + .env, env var overrides config.json (was src/config.py)
│   │   └── config.json      # non-secret app config: provider, models, concurrency, paths
│   ├── models/
│   │   └── schemas.py       # Pydantic schemas: ComplaintExtraction, CaseRecord (was src/models.py)
│   ├── components/           # reusable integrations / building blocks
│   │   ├── document_loader.py   # ingestion via LangChain loaders: .txt / .pdf / .docx -> plain text
│   │   └── llm_client.py        # provider abstraction: openai / gemini / anthropic (LangChain chat models); mock (regex) commented out
│   ├── pipeline/              # the ordered business-process steps
│   │   ├── extraction.py        # Task 1: Document -> Structured Extraction
│   │   ├── email_generator.py   # Task 2: Extracted Data -> Customer Email
│   │   ├── summary_generator.py # Task 3: Extracted Data -> Case Summary
│   │   ├── workflow.py          # orchestration + concurrency
│   │   └── report.py            # per-case output files + final_report.csv
│   └── utils/                 # cross-cutting helpers (empty for now)
├── docs/
│   └── Project1_Presentation.pptx
├── main.py                  # CLI entry point
├── requirements.txt
├── .env.example
└── README.md
```

## Setup Instructions

```bash
cd project1_complaint_processing
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Configuration: secrets (`.env`) vs. application config (`config.json`)

Configuration is split by one rule: **if it's secret, it's in `.env`; if it's
not, it's in `src/config/config.json`.** `LLM_PROVIDER`, model names, and
`MAX_WORKERS` aren't secrets — they're decisions about how the app runs, so
they're versioned and reviewable in `config.json` instead of sitting in an
untracked `.env` file. An environment variable of the same name (upper-cased)
still **overrides** `config.json` when set, for a one-off run without editing
the committed file — e.g. `LLM_PROVIDER=mock python main.py` for a single
test, without touching `config.json`. Both are read once, in
`src/config/settings.py`, at process startup (first import), not re-read
per-call.

**Secrets — `.env`** (copy from `.env.example`, never commit the real file):

| Variable          | Required | Description |
|-------------------|----------|-------------|
| `OPENAI_API_KEY`  | Only if `llm_provider: "openai"` | Your OpenAI API key |
| `GEMINI_API_KEY`  | Only if `llm_provider: "gemini"` | Your Gemini API key. `GOOGLE_API_KEY` is also accepted as a fallback (used only if `GEMINI_API_KEY` is unset) since that's the name Google AI Studio itself tells you to use — see `src/config/settings.py`. A real key always starts with `AIza`; if the batch fails with `API_KEY_INVALID`, double-check that prefix (capital "I", not a lowercase "l" — easy to mistype) |
| `ANTHROPIC_API_KEY` | Only if `llm_provider: "anthropic"` | Your Anthropic API key (from [console.anthropic.com](https://console.anthropic.com/)), starts with `sk-ant-` |

**Application config — `src/config/config.json`** (versioned, safe to commit and review in a PR):

| Key            | Default (in `config.json`) | Description |
|----------------|------|-------------|
| `llm_provider` | `anthropic`¹ — effectively **required**, since `mock` is currently non-functional (see below) | `openai`, `gemini`, or `anthropic`. (`mock` is also a valid registry key, but `MockLLMProvider` is commented out in `src/components/llm_client.py`, so selecting it now raises a clear "no provider available" error instead of running — see the "Running Without an LLM" section) |
| `openai_model` | `gpt-4o-mini` | OpenAI model name |
| `gemini_model` | `gemini-1.5-flash`¹ | Gemini model name |
| `anthropic_model` | `claude-haiku-4-5-20251001` | Claude model name |
| `max_workers`  | `4`¹ | Batch concurrency (invalid/zero values fall back to a safe default of 4/1) |
| `data_dir`, `output_dir`, `log_dir` | `data`, `output`, `logs` | Folder overrides, resolved relative to the project root |

¹ Ship-committed `config.json` may currently hold a different value than
this README default (e.g. a specific provider or model picked for local
testing) — the table shows what `settings.py` falls back to if a key is
*removed* from `config.json` entirely, not necessarily what's checked in
right now. Check `src/config/config.json` directly for the live values.

Setting `llm_provider` to `openai`, `gemini`, or `anthropic` (with the
matching API key in `.env`) switches every extraction/generation call to
that real LLM with no other code changes, since all three providers
implement the same `BaseLLMProvider` interface.

### Running Without an LLM (offline / no API key)

The project was originally built so it **runs fully offline by default**
(`llm_provider: "mock"`) via a deterministic rule-based `MockLLMProvider` —
no API key, no network call, no cost. That class still exists in
`src/components/llm_client.py`, but it is **currently commented out** (along
with its `_PROVIDER_REGISTRY` entry and the `get_provider()` special-case
that used to give `"mock"` its own explanatory error — that block is also
commented out right now), so every run requires a real provider and a valid
API key. Running with `llm_provider: "mock"` (or any other value not in
`_PROVIDER_REGISTRY`) fails fast with the generic registry-lookup error:

```
Cannot initialize LLM provider 'mock': Unknown LLM_PROVIDER: mock
```

(exit code `1`, logged cleanly — see Error Handling & Exit Codes below; it
is not a crash, but it's also not the more helpful, mock-specific message
this project has used at other points — see "A dormant guardrail" below).
**To restore offline/no-key testing**, uncomment the `MockLLMProvider`
class and its `"mock": MockLLMProvider` line in
`src/components/llm_client.py` (both are clearly marked with a comment
explaining this), then set `llm_provider` to `"mock"` in `config.json`.

**A dormant guardrail:** `get_provider()` in `src/components/llm_client.py`
still contains a commented-out special case for `LLM_PROVIDER == "mock"`
that raises a specific, actionable `RuntimeError` ("No LLM provider
available: ... MockLLMProvider is currently commented out ... Set
LLM_PROVIDER to 'openai', 'gemini', or 'anthropic' ... or uncomment
MockLLMProvider ...") instead of the generic message above. It was written
and verified working earlier in this project's history, but is presently
**commented out alongside `MockLLMProvider` itself** — so right now,
selecting `mock` gets the plain "Unknown LLM_PROVIDER" error, not that more
helpful one. Uncommenting that block (independently of `MockLLMProvider`
itself) would restore the better message without restoring the offline
provider.

**Observed in practice** (5-document batch, this project's sample data):

| Provider | Calls | Result | Wall time | Notes |
|---|---|---|---|---|
| `mock` (while it was still enabled) | 15 (local, no network) | 5/5 success | <0.2s | Free, offline, regex/templates — lower prose quality. Now commented out; see "Running Without an LLM" above |
| `gemini` (free tier) | 15 | Partial — extraction succeeded for all 5, but several email/summary calls failed once the **20 requests/day** free quota was exhausted | ~6 min (1st run, heavy `429`/`503` retries) → quota exhausted on a 2nd run same day | LangChain's retry/backoff absorbed transient errors but couldn't do anything once the daily cap was hit |
| `anthropic` (`claude-haiku-4-5-20251001`) | 15 | 5/5 success, 0 retries needed | 11.02s | Fastest and most natural-reading output of the three real-LLM runs tested |

This isn't a benchmark claim about the providers generally — just what was
observed running this specific workload with free/low tier keys during
development.

## How to Run

```bash
python main.py    # batch-processes every eligible file in data/ (fixed input folder by design)
```

Logs stream to the console and to `logs/app.log`. Outputs land in `output/`.

## Sample Input

`data/` ships with 5 sample complaints covering all three required formats:

```
data/
├── complaint_001.pdf   (Product Defect, escalation requested)
├── complaint_002.pdf   (Billing — duplicate charge, resolved)
├── complaint_003.txt   (Delivery delay, resolved)
├── complaint_004.docx  (Account lockout, escalation requested)
└── complaint_005.pdf   (Service quality complaint, pending review)
```

## Sample Output

`output/structured_data/complaint_001.json` — real output from a
`LLM_PROVIDER=anthropic` (`claude-haiku-4-5-20251001`) run:

```json
{
  "customer_name": "Priya Sharma",
  "email": "priya.sharma@example.com",
  "phone_number": "+91-9876543210",
  "complaint_category": "Product Defect",
  "issue_description": "Customer purchased a wireless router (XR-200) that stopped working after five days of use. The device overheats within minutes of being switched on and disconnects randomly, persisting even after two reset attempts and impacting work from home setup.",
  "resolution_provided": "Pending. No replacement has been arranged yet.",
  "is_complaint": "Yes",
  "escalation_required": "Yes",
  "supporting_document_available": "Yes",
  "overall_case_status": "Open"
}
```

`output/customer_emails/complaint_001.txt` (same run):

```
**Subject: Re: Your XR-200 Wireless Router Support Case**

Dear Priya Sharma,

Thank you for contacting us, and I sincerely apologize for the issues you're
experiencing with your XR-200 wireless router.

I have reviewed your case regarding the device overheating and random
disconnections that began after five days of use. I understand how
frustrating this must be, especially when it's affecting your work-from-home
setup. I appreciate you taking the time to attempt troubleshooting steps,
and I note that you have supporting documentation for this issue.

Your case requires escalation due to the nature of the product defect
you've reported. I am forwarding your complaint to our technical team for
priority review, and they will contact you shortly to discuss next steps.
...
Best regards,
Customer Support Team
```

`output/final_report.csv` consolidates one row per case with every field
above plus `source_file` and `processing_errors`.

## Key Design Decisions

- **Provider abstraction over a hard OpenAI/Gemini dependency.** The rest of
  the app only talks to `BaseLLMProvider`, so swapping LLM backends (or
  restoring the offline `MockLLMProvider`, currently commented out) never
  touches `pipeline/workflow.py`, `pipeline/extraction.py`, etc.
- **Pydantic as the contract, not the raw LLM response.** `ComplaintExtraction`
  is validated structured data; nothing downstream parses free text.
- **Explicit orchestration.** Each AI task is its own module/function, chained
  in `pipeline/workflow.py`, so extraction, email generation and summary generation
  can be tested, replaced, or re-ordered independently.
- **Graceful degradation at every layer.** A corrupt file is skipped during
  ingestion; a failed email/summary generation is recorded in
  `processing_errors` instead of crashing the batch; a fully-failed document
  is excluded from the report but logged.
- **Concurrency, not just "a loop".** Independent documents run concurrently
  via `ThreadPoolExecutor`, and each document's independent email/summary
  generation tasks run concurrently via LangChain's `RunnableParallel` —
  demonstrating real workflow orchestration rather than one large
  sequential/monolithic LLM call.
- **`tqdm` progress is per document, not per LLM call.** An earlier version
  ticked once per LLM call (`total = documents × 3`), but that produced an
  uneven, hard-to-read bar under real concurrency (ticks arriving in bursts
  of 1, 3, 2... rather than clean percentages). `run_batch()` now ticks
  once per document, only from the main thread inside its `as_completed`
  loop — a 5-document batch advances in clean 20% steps, and since nothing
  else ever calls `.update()`, no lock is needed at all. Verified with an
  isolated failure-injection test that the bar still reaches exactly 100%
  even when one document fails extraction entirely (the tick happens in a
  `finally` block regardless of success/failure).
- **Fixed input folder, not a general file picker.** `main.py` always reads
  from `config.DATA_DIR` (`data/`) — there is no path override flag — because
  this is a batch job over one designated drop folder, not a general-purpose
  document processor.
- **LangChain for ingestion and LLM calling, not raw SDKs.** `components/document_loader.py`
  uses LangChain's `TextLoader`/`PyPDFLoader`/`Docx2txtLoader`, and
  `OpenAIProvider`/`GeminiProvider`/`AnthropicProvider` wrap
  `ChatOpenAI`/`ChatGoogleGenerativeAI`/`ChatAnthropic` with
  `.with_structured_output(ComplaintExtraction)` instead of calling the
  OpenAI/Google/Anthropic SDKs directly. This gets automatic retry/backoff on
  transient `429`/`503` errors for free, and keeps all three providers'
  structured output wired to the exact same Pydantic schema. The
  `MockLLMProvider` was untouched by this — it has no LLM to wrap, so it
  stayed pure regex/templates (it's now commented out separately; see below).
- **`MockLLMProvider` is commented out, not deleted.** It's still fully
  present in `src/components/llm_client.py`, prefixed line-by-line with `#`, with a
  banner comment directly above explaining exactly what to uncomment (the
  class itself + its `_PROVIDER_REGISTRY` entry) to restore it. `get_provider()`
  also still contains a commented-out special case for
  `LLM_PROVIDER == "mock"` that raises a specific "No LLM provider
  available" `RuntimeError` with those same instructions, rather than the
  generic "Unknown LLM_PROVIDER" message every other invalid value gets —
  but that special case is **presently commented out too**, so selecting
  `mock` right now gets the plain generic message, not the more helpful one
  (see "A dormant guardrail" above). Verified either way fails cleanly
  (exit `1`, clean log line) rather than crashing, and that
  `LLM_PROVIDER=anthropic` is unaffected.
- **Adding `AnthropicProvider` touched exactly two files.** `config/settings.py`
  (two new env vars) and `components/llm_client.py` (one new ~25-line class +
  one registry entry) — `pipeline/workflow.py`, `pipeline/extraction.py`,
  `pipeline/email_generator.py`, `pipeline/summary_generator.py`,
  `pipeline/report.py` and `main.py` were not touched at all.
  This is the provider abstraction paying for itself: the fourth backend was
  wired in, tested, and run for real in a single session with zero risk to
  the orchestration logic.
- **`src/` is split into `config/` / `models/` / `components/` / `pipeline/` /
  `utils/`**, not a flat list of files. `components/` holds reusable
  integrations that don't know about the business process (document loading,
  LLM providers); `pipeline/` holds the ordered business-process steps
  (extraction → email/summary generation → report) that *do* know the
  process shape. This is purely an import-path reorganization — moving a
  file didn't change its internal logic, only where other modules reach it
  from. One real bug surfaced by the move and fixed immediately:
  `BASE_DIR = Path(__file__).resolve().parent.parent` in `config/settings.py`
  assumed the file lived directly in `src/`; moving it one level deeper into
  `src/config/` silently pointed `BASE_DIR` at `src/` instead of the project
  root until a third `.parent` was added. Verified by confirming `output/`,
  `logs/`, and `data/` still resolve to the project root, not inside `src/`.
- **Secrets and application config are split by one rule: secret → `.env`,
  not secret → `src/config/config.json`.** `LLM_PROVIDER`, model names, and
  `MAX_WORKERS` used to live in `.env` alongside the actual API keys, which
  meant a genuinely non-secret decision (which model to use) was sitting in
  an untracked, un-reviewable file. `config/settings.py` now reads secrets
  via `os.getenv()` only, and everything else via a small `_setting()`
  helper that checks the environment first and falls back to `config.json`
  — so `config.json` is the normal, versioned source of truth, but a stray
  env var (`LLM_PROVIDER=mock python main.py`) still overrides it for a
  one-off run without editing the committed file. Verified both paths work:
  `config.json`'s value is picked up with no env var set, and an env var of
  the same name overrides it when present.

## Error Handling & Exit Codes

Every failure-prone step in `main.py` is individually guarded so a single
bad input, missing key, or disk error produces one clear log line instead of
a raw Python traceback:

| Stage | Failure | Behavior |
|---|---|---|
| Ingestion | `data/` folder missing | Logged as an error, process exits `1` |
| Ingestion | A specific file is corrupt/unreadable/empty | Skipped with a warning; batch continues |
| Ingestion | No eligible files found at all | Logged as an error, process exits `1` |
| Provider init | `LLM_PROVIDER=openai`/`gemini`/`anthropic` with no matching API key | Logged as an error, process exits `1` |
| Provider init | `llm_provider` is `mock` or any other value not in `_PROVIDER_REGISTRY` (`MockLLMProvider` is currently commented out) | Logged as `Unknown LLM_PROVIDER: <value>`, process exits `1` |
| Extraction | A specific document fails structured extraction (e.g. empty/unparseable LLM response, rate limit, quota exhausted) | That document is excluded from `final_report.csv` and logged; the rest of the batch continues |
| Generation | Email or summary generation fails for a document | That document's `CaseRecord` is still produced, with the failed field blank and the error text recorded in `processing_errors` |
| Output write | Writing one case's JSON/email/summary fails (e.g. permissions) | Logged per file; other cases still get written |
| Output write | Writing `final_report.csv` itself fails | Logged as an error, process exits `1` |
| Anything else | Unexpected bug | Full traceback logged via `logger.exception`, process exits `2` |
| User | `Ctrl-C` | Process exits `130` |

`python main.py`'s exit code is therefore meaningful for scripting/CI:
`0` = fully successful, `1` = a known/handled failure, `2` = an unexpected
bug, `130` = interrupted.

## Limitations

- `MockLLMProvider` is currently commented out, so a real `LLM_PROVIDER` +
  API key is required to run the project at all right now — there is no
  zero-cost offline path until it's uncommented (see "Running Without an
  LLM" above). When it *was* enabled, it used heuristics/regex rather than
  a true LLM — good for offline grading/demo, but real OpenAI/Gemini/Anthropic
  mode should still be used to evaluate actual GenAI quality.
- Text extraction for scanned/image-only PDFs is not supported (no OCR).
- `ThreadPoolExecutor` is sufficient for this workload (I/O-bound LLM calls)
  but would not scale to very large batches without a task queue.
- A free-tier Gemini key is heavily rate-limited: a 5-document batch can take
  several minutes (observed ~6 min) because LangChain's retry/backoff keeps
  retrying `429`/`503` responses rather than failing fast. This is expected,
  not a bug — a paid tier removes the wait.
- `langchain-community` (used for the document loaders) is in the process of
  being sunset upstream in favor of smaller standalone integration packages;
  it still works today but may need a follow-up migration later.

## Demonstration

See `docs/Project1_Presentation.pptx` for an architecture walkthrough, or run
`python main.py` and inspect `output/` + `logs/app.log` for a live demo.
