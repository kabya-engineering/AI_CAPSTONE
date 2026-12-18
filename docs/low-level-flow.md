# Low-Level Flow — Developer Reference

Audience: a developer reading `src/` for the first time. Covers the exact
call graph between modules/classes under the current package layout
(`src/config/`, `src/models/`, `src/components/`, `src/pipeline/`,
`src/utils/`), the concurrency structure (`RunnableParallel` for
email/summary, `ThreadPoolExecutor` for cross-document batching), every
config value (what it holds, where it's read from, when it's loaded, which
module consumes it), the error-handling paths in `main.py` (including the
"no LLM provider available" case now that `MockLLMProvider` is commented
out), and the LCEL chain architecture (`prompt | llm | parser`, invoked via
`.invoke(...)`) used for every real-provider LLM call.

---

## 0. Package Layout

```
src/
├── config/
│   └── settings.py        # env-driven configuration (was src/config.py)
├── models/
│   └── schemas.py         # Pydantic schemas (was src/models.py)
├── components/             # reusable integrations -- don't know the business process
│   ├── document_loader.py
│   └── llm_client.py
├── pipeline/                # the ordered business-process steps -- do know the process shape
│   ├── extraction.py
│   ├── email_generator.py
│   ├── summary_generator.py
│   ├── workflow.py           # orchestrator
│   └── report.py
└── utils/                   # cross-cutting helpers (empty for now)
```

This is a pure import-path reorganization of what was previously a flat
`src/*.py` list — moving a file didn't change its internal logic, only
where other modules import it from. **One real bug surfaced by the move**:
`BASE_DIR = Path(__file__).resolve().parent.parent` in `config/settings.py`
assumed the file lived directly in `src/`; moving it one directory deeper
(`src/config/settings.py`) silently pointed `BASE_DIR` at `src/` instead of
the project root, until a third `.parent` was added
(`config/settings.py:20`, after later edits shifted it down from its
original line 10). Verified directly: ran the full pipeline and
confirmed `output/`, `logs/`, `data/` still resolve at the project root, not
nested inside `src/`.

A second, smaller bug the move surfaced: `get_provider()`'s "no provider
available" error message (`components/llm_client.py:311-319`) hardcoded the
literal string `"src/llm_client.py"` twice, pointing a user at the wrong
path after the file moved to `src/components/llm_client.py`. Fixed in the
same pass; re-verified the corrected message prints exactly
`src/components/llm_client.py` in both places.

---

## 1. Component Diagram

```mermaid
classDiagram
    class main_py {
        +setup_logging() void
        +main() int
    }
    class config_settings {
        +DATA_DIR : Path
        +OUTPUT_DIR : Path
        +STRUCTURED_DATA_DIR : Path
        +CUSTOMER_EMAILS_DIR : Path
        +CASE_SUMMARIES_DIR : Path
        +FINAL_REPORT_PATH : Path
        +LOG_DIR : Path
        +SUPPORTED_EXTENSIONS : set
        +LLM_PROVIDER : str
        +OPENAI_API_KEY : str
        +OPENAI_MODEL : str
        +GEMINI_API_KEY : str
        +GEMINI_MODEL : str
        +ANTHROPIC_API_KEY : str
        +ANTHROPIC_MODEL : str
        +MAX_WORKERS : int
        +ensure_directories() void
    }
    class models_schemas {
        +ComplaintExtraction
        +CaseRecord
        +YesNo
        +CaseStatus
    }
    class document_loader {
        +LoadedDocument
        +DocumentLoadError
        +load_document(path) LoadedDocument
        +load_all_documents(folder) tuple~list,list~
        -_load_with_langchain(path) str
    }
    class LangChainLoaders {
        <<external: langchain_community.document_loaders>>
        TextLoader
        PyPDFLoader
        Docx2txtLoader
    }
    class llm_client {
        +EXTRACTION_SYSTEM_PROMPT : str
        +EMAIL_SYSTEM_PROMPT : str
        +SUMMARY_SYSTEM_PROMPT : str
        +get_provider() BaseLLMProvider
        -_message_text(response) str
    }
    class LangChainChatModels {
        <<external: langchain_openai / langchain_google_genai / langchain_anthropic>>
        ChatOpenAI
        ChatGoogleGenerativeAI
        ChatAnthropic
    }
    class BaseLLMProvider {
        <<abstract>>
        +extract_structured(text) ComplaintExtraction
        +generate_text(system_prompt, user_prompt) str
    }
    class MockLLMProvider {
        <<commented out -- see 1.1>>
    }
    class _LangChainChatProvider {
        <<shared base for real providers -- see 1.3>>
    }
    class OpenAIProvider
    class GeminiProvider
    class AnthropicProvider
    class workflow {
        +process_document(provider, doc) CaseRecord
        +run_batch(provider, docs, max_workers) tuple~list,list~
        -_safe_generation_step(label, task_fn, provider, extraction, name) dict
    }
    class extraction {
        +extract_case_data(provider, text) ComplaintExtraction
    }
    class email_generator {
        +generate_customer_email(provider, extraction) str
    }
    class summary_generator {
        +generate_case_summary(provider, extraction) str
    }
    class report {
        +save_case_outputs(record) void
        +build_final_report(records, path) void
    }

    MockLLMProvider --|> BaseLLMProvider
    _LangChainChatProvider --|> BaseLLMProvider
    OpenAIProvider --|> _LangChainChatProvider
    GeminiProvider --|> _LangChainChatProvider
    AnthropicProvider --|> _LangChainChatProvider

    main_py --> config_settings : ensure_directories(), LOG_DIR, OUTPUT_DIR
    main_py --> document_loader : load_all_documents()
    main_py --> llm_client : get_provider()
    main_py --> workflow : run_batch()
    main_py --> report : save_case_outputs(), build_final_report()

    document_loader --> config_settings : DATA_DIR, SUPPORTED_EXTENSIONS
    document_loader --> LangChainLoaders : one loader class per file suffix

    llm_client --> config_settings : LLM_PROVIDER, *_API_KEY, *_MODEL
    llm_client --> models_schemas : ComplaintExtraction
    OpenAIProvider --> LangChainChatModels : ChatOpenAI + with_structured_output()
    GeminiProvider --> LangChainChatModels : ChatGoogleGenerativeAI + with_structured_output()
    AnthropicProvider --> LangChainChatModels : ChatAnthropic + with_structured_output()

    workflow --> config_settings : MAX_WORKERS (default arg)
    workflow --> document_loader : LoadedDocument (type only)
    workflow --> extraction
    workflow --> email_generator
    workflow --> summary_generator
    workflow --> llm_client : BaseLLMProvider (type only)
    workflow --> models_schemas : CaseRecord

    extraction --> llm_client : BaseLLMProvider.extract_structured()
    extraction --> models_schemas : ComplaintExtraction

    email_generator --> llm_client : EMAIL_SYSTEM_PROMPT, generate_text()
    summary_generator --> llm_client : SUMMARY_SYSTEM_PROMPT, generate_text()

    report --> config_settings : *_DIR, FINAL_REPORT_PATH
    report --> models_schemas : CaseRecord
```

**Reading this diagram:** `pipeline/workflow.py` is the only module that
imports from all three task modules (`extraction`, `email_generator`,
`summary_generator`) plus `components/llm_client.py` and
`models/schemas.py` — it is the orchestrator, intentionally the only place
that knows the three-step shape of the pipeline. No task module imports
another task module; they are siblings that only share the
`BaseLLMProvider` contract and the `ComplaintExtraction` data contract.
`components/` (document loading, LLM providers) holds integrations that
don't know the business process exists; `pipeline/` holds the steps that do.

### 1.1 `MockLLMProvider` internal logic (hardened during review, now commented out)

**Status: `MockLLMProvider` is currently commented out** in its entirety
(`components/llm_client.py:81-219`, every line prefixed with `#`), along
with its `_PROVIDER_REGISTRY` entry (`components/llm_client.py:304`). A
banner comment directly above it (`components/llm_client.py:75-80`)
explains exactly what to uncomment to restore it.

`get_provider()` (`components/llm_client.py:311-325`) also still contains a
commented-out special case for `config.LLM_PROVIDER == "mock"`
(`components/llm_client.py:312-319`) that raises a specific, actionable
`RuntimeError` ("No LLM provider available: ...") instead of the generic
"Unknown LLM_PROVIDER" `ValueError` every other invalid value gets. **That
special case is presently commented out too, alongside `MockLLMProvider`
itself** — so right now, selecting `mock` falls through to the plain
`_PROVIDER_REGISTRY.get(...)` lookup (`components/llm_client.py:321-324`)
and raises the generic `ValueError(f"Unknown LLM_PROVIDER: {config.LLM_PROVIDER}")`,
not the more helpful message. Confirmed live: `LLM_PROVIDER=mock python
main.py` currently logs `Cannot initialize LLM provider 'mock': Unknown
LLM_PROVIDER: mock`. Either way, `main.py`'s existing
`except (RuntimeError, ValueError)` around `get_provider()` (`main.py:59-63`)
needs no changes — it already treats both exception types identically (log
+ exit `1`); only the message text a user sees differs.

The rest of this subsection documents the mock provider's internal logic as
it exists in the commented-out code — accurate if/when it's uncommented,
and worth understanding since it isn't just a stub: it has real heuristic
logic, including two bugs that were found and fixed during an earlier code
review pass (before it was later disabled entirely):

- **Category classification** (`components/llm_client.py:112-118`): picks
  the category whose keyword list has the **highest total match count**
  across the document text, not the first category whose keyword appears
  anywhere. *Previously* it returned on first match, so a document about an
  account lockout that merely mentioned "invoices" in passing was mis-tagged
  `Billing` instead of `Account Access`, because `Billing` was checked first
  in `_CATEGORY_KEYWORDS` and matched before `Account Access` got evaluated.
- **Escalation detection** (`components/llm_client.py:130-140`): only looks
  at the text *inside* the `Escalation Information:` line, and explicitly
  excludes it if that line says "no escalation" / "not required".
  *Previously* it also set escalation to `Yes` if the substring `"escalat"`
  appeared **anywhere** in the whole document — so "Escalation Information:
  No escalation required" was flagged as requiring escalation, purely
  because the word itself was present.
- **Template dispatch** (`components/llm_client.py:179`): `generate_text()`
  compares `system_prompt == EMAIL_SYSTEM_PROMPT` (equality) instead of
  `system_prompt is EMAIL_SYSTEM_PROMPT` (identity). The `is` check only
  worked because both call sites happen to import the exact same string
  object; any caller constructing an equal-but-distinct string would have
  silently hit the summary template instead of the email template, with no
  error raised.

### 1.2 LangChain integration points

Both ingestion and LLM calling go through LangChain rather than calling
`pypdf`/`python-docx`/the OpenAI/Google/Anthropic SDKs directly:

- **`components/document_loader.py:7,24-39`** — `_load_with_langchain()`
  picks `TextLoader` / `PyPDFLoader` / `Docx2txtLoader` by file suffix. Each
  `.load()` call returns a `list[langchain_core.documents.Document]` (one per
  PDF page, or a single element for `.txt`/`.docx`); joining every
  `doc.page_content` reconstructs the same full-text string the rest of the
  pipeline expects — `LoadedDocument` itself is unchanged, so nothing
  downstream of `document_loader.py` had to change for this migration.
- **`components/llm_client.py:251-259` (`OpenAIProvider.__init__`),
  `267-275` (`GeminiProvider.__init__`), `283-291`
  (`AnthropicProvider.__init__`)** — all three lazily `import` their
  LangChain chat model class inside `__init__` (not at module top),
  preserving the design property that `LLM_PROVIDER=mock` (if uncommented)
  never requires `langchain_openai`, `langchain_google_genai`, or
  `langchain_anthropic` to be installed. `langchain_core.prompts.ChatPromptTemplate`
  and `langchain_core.runnables.RunnableLambda` *are* top-level imports
  (`components/llm_client.py:22-23`) since they're lightweight,
  always-present transitive dependencies regardless of which provider is
  active.
- **`.with_structured_output(ComplaintExtraction)`** (`components/llm_client.py:257`,
  `273`, `289`) is doing the heavy lifting for structured extraction: it
  binds `ComplaintExtraction`'s JSON schema to the model as a
  tool/function-calling spec, and parses the model's tool-call response
  straight back into a validated `ComplaintExtraction` instance — so
  `extract_structured()` never manually parses JSON itself, for any of the
  three real providers.
- **Adding `AnthropicProvider` required editing exactly two files**:
  `config/settings.py` (`ANTHROPIC_API_KEY`/`ANTHROPIC_MODEL`, two lines)
  and `components/llm_client.py` (one ~15-line class at `278-291` + one
  line in `_PROVIDER_REGISTRY` at `307`). `pipeline/workflow.py`,
  `pipeline/extraction.py`, `pipeline/email_generator.py`,
  `pipeline/summary_generator.py`, `pipeline/report.py` and `main.py` were
  not touched — the concrete payoff of the `BaseLLMProvider` abstraction.
- **Retry/backoff is now LangChain's responsibility, not ours.** All three
  chat model wrappers retry transient errors (`429` rate-limit, `503`
  service unavailable) automatically before raising. Observed directly, with
  meaningfully different results per provider on the same 5-document batch:

  | Provider | Calls | Result | Wall time |
  |---|---|---|---|
  | `gemini` (free tier) | 15 | Partial — extraction succeeded for all 5, several email/summary calls failed once the free tier's 20-requests/day quota was exhausted | ~6 min (1st run, heavy `429`/`503` retry cycles) → immediate `RESOURCE_EXHAUSTED` once the daily cap was hit on a later run |
  | `anthropic` (`claude-haiku-4-5-20251001`) | 15 | 5/5 success, 0 retries needed | 11.0s–12.8s across many separate runs |

  A developer watching `logs/app.log` mid-run and seeing nothing between log
  lines for a minute+ (as happened with Gemini) should read that as
  "retrying", not "hung" — but should also know that retries cannot help
  once a *daily quota* (as opposed to a per-minute rate limit) is exhausted;
  `RESOURCE_EXHAUSTED` with a multi-hour `retryDelay` means the key is done
  for the day, and the per-document failure path
  (`pipeline/workflow.py:33-41`) is what prevents that from taking down the
  whole batch.

### 1.3 The two LCEL chains (`prompt | llm | parser`)

`components/llm_client.py:49-64` defines two `ChatPromptTemplate` objects
shared by every real provider:

```python
EXTRACTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", EXTRACTION_SYSTEM_PROMPT),
    ("human", "Complaint document:\n\n{document_text}"),
])

TEXT_GENERATION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "{system_prompt}"),
    ("human", "{user_prompt}"),
])
```

Each concrete provider's `__init__` composes these into two real `Runnable`
chains via the `|` operator (`components/llm_client.py:258-259`, `274-275`,
`290-291` for OpenAI/Gemini/Anthropic respectively):

```python
structured_llm = self._llm.with_structured_output(ComplaintExtraction)
self._extraction_chain = EXTRACTION_PROMPT | structured_llm
self._text_chain = TEXT_GENERATION_PROMPT | self._llm | RunnableLambda(_message_text)
```

- **Extraction chain** = `prompt | llm` — `with_structured_output(...)` has
  *already* fused "llm + parser" into one Runnable (it binds the schema as a
  tool-call spec and parses the tool-call response back into a
  `ComplaintExtraction`), so no separate parser stage is needed.
- **Text-generation chain** = `prompt | llm | parser` — `RunnableLambda(_message_text)`
  (`components/llm_client.py:294-300`) is the explicit parser stage: it
  wraps the plain Python helper function as a `Runnable` so it can sit in
  the chain, pulling `.content` out of the model's `AIMessage` response
  (handling the edge case where a provider returns content as a list of
  parts instead of a string).

Both chains are built **once per provider instance**, in `__init__` — not
rebuilt per call — so `_LangChainChatProvider.extract_structured()` and
`.generate_text()` (`components/llm_client.py:235-243`) reduce to one
`.invoke(...)` call each:

```python
def extract_structured(self, document_text: str) -> ComplaintExtraction:
    result = self._extraction_chain.invoke({"document_text": document_text})
    ...

def generate_text(self, system_prompt: str, user_prompt: str) -> str:
    text = self._text_chain.invoke({"system_prompt": system_prompt, "user_prompt": user_prompt})
    return text.strip()
```

Because `OpenAIProvider`/`GeminiProvider`/`AnthropicProvider` now only
differ in how `self._llm` gets constructed, `extract_structured`/
`generate_text` live exactly once, in the shared `_LangChainChatProvider`
base class (`components/llm_client.py:222-243`) — each concrete subclass
only implements `__init__`.

### 1.4 `RunnableParallel` for per-document concurrency

The per-document fan-out (email generation + case-summary generation, §3 of
the sequence diagram below) is also a LangChain construct, not a raw
`ThreadPoolExecutor`. `pipeline/workflow.py:60-67`:

```python
generation_step = RunnableParallel(
    email=RunnableLambda(lambda ex: _safe_generation_step("Email", generate_customer_email, provider, ex, document.path.name)),
    summary=RunnableLambda(lambda ex: _safe_generation_step("Summary", generate_case_summary, provider, ex, document.path.name)),
)
results = generation_step.invoke(extraction)
```

`RunnableParallel` fans one input (`extraction`) out to every named branch
and runs them concurrently, collecting a dict keyed by branch name — proven
to genuinely run concurrently (not sequentially) with an isolated timing
test: two 1-second `RunnableLambda`s through `RunnableParallel.invoke()`
completed in 1.01s, not ~2.0s.

**Preserving per-task error isolation was the one real design problem
here.** By default, if one branch inside a `RunnableParallel` raises, the
whole `.invoke()` call raises — which would have broken the existing
behavior where an email-generation failure must not discard an
already-succeeded summary (or vice versa). `_safe_generation_step()`
(`pipeline/workflow.py:33-41`) solves this by catching the exception
*inside* each branch and returning `{"text": ..., "error": ...}` instead of
letting it propagate — so `RunnableParallel` always succeeds at the chain
level, and `process_document()` (`pipeline/workflow.py:44-78`) reads
`results["email"]["error"]` / `results["summary"]["error"]` to populate
`CaseRecord.processing_errors` (`pipeline/workflow.py:70`). Verified
directly: forcing one branch to raise left the other branch's result
completely intact.

**Scope note:** the *outer*, batch-level concurrency — running all N
documents in a batch concurrently (`run_batch()`,
`pipeline/workflow.py:81-116`) — deliberately stays on `ThreadPoolExecutor`
(`pipeline/workflow.py:103`). `RunnableParallel` is built for a small, fixed
set of named branches (here: exactly `email` + `summary`); LangChain's
idiomatic answer for a dynamically-sized list is `chain.batch(items)`,
which doesn't offer the same per-item `try/except` isolation `run_batch()`
relies on (`pipeline/workflow.py:105-113`). Converting that layer too would
be a larger, different change to the batch-error-handling semantics, not a
drop-in substitution.

### 1.5 `tqdm` progress bar — one tick per document, not per LLM call

`run_batch()` (`pipeline/workflow.py:102`) wraps the whole batch in a
`tqdm` bar sized to the number of *documents*, not the number of LLM calls:

```python
with tqdm(total=len(documents), desc="Documents", unit="doc") as progress:
    ...
    for future in as_completed(future_to_doc):
        ...
        finally:
            progress.update(1)
```

**This wasn't the first design tried.** An earlier version ticked once per
LLM call (`total = documents × 3`, one tick per extraction/email/summary),
with the tick sites spread across `_safe_generation_step()` and
`process_document()` and a `threading.Lock` guarding every `.update(1)`
call, since both the outer `ThreadPoolExecutor` and the inner
`RunnableParallel` would tick the same object from different threads. It
worked, but produced an uneven bar in practice — under real concurrency,
ticks arrived in bursts (`0→1→3→5→6→7→9→10...`) rather than clean
percentages, which read poorly for a human watching the terminal.

The per-document version is both simpler and better-looking:

- **One tick site, in one place** (`pipeline/workflow.py:112-113`, inside
  the `as_completed` loop's `finally`), instead of three tick sites spread
  across two functions.
- **No locking needed at all.** `as_completed()` yields completed futures
  one at a time *in the main thread that's iterating it* — `process_document()`
  itself (`pipeline/workflow.py:44-78`) and `_safe_generation_step()`
  (`pipeline/workflow.py:33-41`) no longer take a `progress` parameter or
  know tqdm exists. Nothing calls `.update()` from a worker thread, so
  there's no concurrent-write race to guard against.
- **Clean, predictable percentages.** A 5-document batch advances in exact
  20% steps (`0% → 20% → 40% → 60% → 80% → 100%`) regardless of how many
  LLM calls each document makes internally, or how unevenly those calls
  happen to complete. Observed directly against the real Anthropic API:
  `0% → 20% → 60% → 80% → 100%` (two documents finished close together,
  hence the jump from 20 to 60 — still clean document-level steps, not
  call-level noise).
- **Failure accounting is trivial, not a subtlety.** The old version needed
  an explicit compensating `progress.update(CALLS_PER_DOCUMENT - 1)` when a
  document failed, to account for the two email/summary ticks that would
  otherwise never fire. The new version doesn't need this at all: the
  `finally: progress.update(1)` (`pipeline/workflow.py:112-113`) sits
  *outside* the `try/except` around `future.result()`
  (`pipeline/workflow.py:107-111`), so it fires exactly once per document
  regardless of whether that document succeeded or raised. Verified with an
  isolated test: 3 documents (1 forced to fail extraction) against a
  `total=3` bar reached exactly `3/3`.

---

## 2. Sequence Diagram — one full run of `python main.py`

```mermaid
sequenceDiagram
    actor User
    participant Main as main.py
    participant Cfg as config/settings.py
    participant Loader as components/document_loader.py
    participant LLM as components/llm_client.py
    participant WF as pipeline/workflow.py
    participant Ext as pipeline/extraction.py
    participant Email as pipeline/email_generator.py
    participant Summ as pipeline/summary_generator.py
    participant Rep as pipeline/report.py
    participant Prov as BaseLLMProvider instance

    User->>Main: python main.py

    rect rgb(240,240,250)
    note over Main,Cfg: Module import phase (happens once, before main() body runs)
    Main->>Cfg: import src.config.settings as config
    activate Cfg
    Cfg->>Cfg: load_dotenv()  → reads .env into process env
    Cfg->>Cfg: read every os.getenv(...) into module-level constants
    deactivate Cfg
    end

    Main->>Main: setup_logging()
    Main->>Cfg: ensure_directories()
    Cfg-->>Main: data/, output/{structured_data,customer_emails,case_summaries}/, logs/ created

    Main->>Loader: load_all_documents(config.DATA_DIR)
    activate Loader
    alt data/ folder does not exist
        Loader-->>Main: raise DocumentLoadError
        Main-->>User: log "Cannot start batch: ..." → exit 1
    else folder exists
        loop for each file in folder (sorted)
            Loader->>Loader: suffix in config.SUPPORTED_EXTENSIONS ?
            alt .txt
                Loader->>Loader: TextLoader(path).load()
            else .pdf
                Loader->>Loader: PyPDFLoader(path).load()  (one Document per page)
            else .docx
                Loader->>Loader: Docx2txtLoader(path).load()
            end
            Loader->>Loader: join page_content across returned Documents
            alt read failed or text blank
                Loader-->>Main: error string appended, file skipped
            else ok
                Loader-->>Main: LoadedDocument(path, text)
            end
        end
    end
    deactivate Loader
    Main-->>Main: documents : list[LoadedDocument], load_errors : list[str]
    alt documents is empty
        Main-->>User: log "No eligible documents found..." → exit 1
    end

    Main->>LLM: get_provider()
    activate LLM
    note right of LLM: a commented-out special case for "mock" (components/llm_client.py:312-319)<br/>would raise a specific RuntimeError here if uncommented -- currently dormant,<br/>so "mock" falls through to the same lookup as any other value
    LLM->>LLM: provider_cls = _PROVIDER_REGISTRY.get(config.LLM_PROVIDER)
    alt provider_cls is None (e.g. "mock", or any unrecognized value)
        LLM-->>Main: raise ValueError(f"Unknown LLM_PROVIDER: {config.LLM_PROVIDER}")
        Main-->>User: log "Cannot initialize LLM provider 'mock': Unknown LLM_PROVIDER: mock" → exit 1
    else
        LLM->>Prov: provider_cls()  (OpenAI / Gemini / Anthropic __init__)
        alt missing API key for selected provider
            Prov-->>LLM: raise RuntimeError
            LLM-->>Main: propagate
            Main-->>User: log "Cannot initialize LLM provider..." → exit 1
        end
    end
    deactivate LLM
    LLM-->>Main: provider

    Main->>WF: run_batch(provider, documents)
    activate WF
    note over WF: ThreadPoolExecutor(max_workers=config.MAX_WORKERS)
    note over WF: tqdm(total=len(documents), desc="Documents", unit="doc") -- see §1.5
    par one thread per document
        WF->>WF: process_document(provider, doc)
        WF->>Ext: extract_case_data(provider, doc.text)
        Ext->>Prov: extract_structured(doc.text)
        note right of Prov: openai/gemini/anthropic: LangChain's with_structured_output()<br/>call — retries 429/503 internally before<br/>returning or raising (see §1.2)
        Prov-->>Ext: ComplaintExtraction (validated Pydantic model)
        Ext-->>WF: extraction

        note over WF: RunnableParallel(email=..., summary=...).invoke(extraction) -- see §1.4
        par email branch (RunnableLambda)
            WF->>Email: generate_customer_email(provider, extraction)
            Email->>Prov: generate_text(EMAIL_SYSTEM_PROMPT, prompt_with_json)
            Prov-->>Email: email text
            Email-->>WF: {"text": email_text, "error": None}
        and summary branch (RunnableLambda)
            WF->>Summ: generate_case_summary(provider, extraction)
            Summ->>Prov: generate_text(SUMMARY_SYSTEM_PROMPT, prompt_with_json)
            Prov-->>Summ: summary text
            Summ-->>WF: {"text": summary_text, "error": None}
        end
        note over WF: each branch wrapped by _safe_generation_step() --<br/>a raised exception becomes {"text": "", "error": "..."}<br/>instead of aborting the other branch's result
        WF-->>WF: CaseRecord(source_file, extraction, results.email.text, results.summary.text, errors)
        WF-->>WF: tqdm.update(1) -- one tick for this whole document (§1.5),<br/>in a finally block so it fires whether the document succeeded or raised
    end
    WF-->>Main: records : list[CaseRecord], batch_errors : list[str]
    deactivate WF

    loop for each record
        Main->>Rep: save_case_outputs(record)
        Rep->>Rep: mkdir structured_data/, customer_emails/, case_summaries/ (if missing)
        Rep->>Rep: write structured_data/<stem>.json
        Rep->>Rep: write customer_emails/<stem>.txt
        Rep->>Rep: write case_summaries/<stem>.txt
        alt OSError (e.g. permissions, disk full)
            Rep-->>Main: raise OSError
            Main-->>Main: save_errors += 1, log, continue loop (other records unaffected)
        end
    end

    Main->>Rep: build_final_report(records)
    alt OSError writing the CSV
        Rep-->>Main: raise OSError
        Main-->>User: log "Failed to write final_report.csv" → exit 1
    else ok
        Rep->>Rep: write output/final_report.csv (one row per record)
    end

    Main-->>User: log line — processed/failed/escalated/save-error counts, elapsed time → exit 0
```

**Process-level guard (`main.py:102-110`):** the `if __name__ == "__main__":`
block wraps the entire `main()` call once more: `KeyboardInterrupt` → exit
`130`; any other unhandled `Exception` → logged with full traceback via
`logger.exception(...)` → exit `2`. This is the last line of defense for
anything the per-stage `try/except` blocks above didn't anticipate.

**Key orchestration points for a developer:**

- `process_document()` (`pipeline/workflow.py:44-78`) is
  sequential-then-parallel: it *must* await `extraction` before either
  generation branch can start (both read `extraction.*` fields), but the
  two generation branches have no dependency on each other, so they run
  through a `RunnableParallel` (`pipeline/workflow.py:60-67`) instead of a
  2-worker `ThreadPoolExecutor` — see §1.4 for the full treatment, including
  how per-branch error isolation is preserved despite `RunnableParallel`'s
  default one-branch-fails-the-whole-call behavior.
- The outer `ThreadPoolExecutor` in `run_batch()`
  (`pipeline/workflow.py:103`) parallelizes across *documents*, bounded by
  `config.MAX_WORKERS` (default 4). A document whose extraction step raises
  is excluded from `records` and surfaces only in `batch_errors`
  (`pipeline/workflow.py:50-54`, `105-113`); a document whose email/summary
  step fails still produces a `CaseRecord` with that field blank and the
  error text appended to `processing_errors`
  (`pipeline/workflow.py:33-41`, `70`).
- A `tqdm` bar (`pipeline/workflow.py:102`) ticks once per *document* (not
  per LLM call) from the main thread only, inside the `as_completed` loop —
  see §1.5 for why that's simpler and reads better than the per-call version
  tried first.
- Threads, not processes: this is correct here because the workload is
  I/O-bound (file reads, HTTP calls to OpenAI/Gemini/Anthropic, or — for the
  mock provider, if uncommented — pure-Python regex, which is fast enough
  that GIL contention is irrelevant at this scale).
- Every exit point in `main.py` is now intentional: `return 1` for a known,
  handled failure (missing `data/`, no eligible files, missing/no LLM
  provider, failed CSV write); `return 0` for success; the outer
  `try/except` in `if __name__ == "__main__":` (`main.py:102-110`) catches
  anything else and returns `2`, so no failure mode exits with an unhandled
  traceback.

---

## 3. Config Reference — what each value holds, where it's used, when it loads

Configuration lives in **`src/config/settings.py`**, split by one rule:
secrets come from environment variables / `.env`; everything else (which
provider, which model, concurrency, folder paths) comes from the versioned
**`src/config/config.json`**. `settings.py` is the only module that touches
either source directly — every other module reads *already-resolved* Python
constants off `config`, never the environment or the JSON file.

### 3.1 When config is loaded, and how the two sources combine

`config/settings.py` has no functions wrapping its constants — they are
**module-level statements**, so they execute exactly once: the first time
anything in the process does `import src.config.settings` (directly, or
via `from src.config import settings as config`). Python caches the module
in `sys.modules` after that, so every later import anywhere else in the
codebase reuses the same already-populated module object — `load_dotenv()`,
the `config.json` read, and every `os.getenv()` call run **once per
process**, not once per import statement.

Concretely, at `config/settings.py:21,23-24`:

```python
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
with CONFIG_PATH.open("r", encoding="utf-8") as _fh:
    _file_config = json.load(_fh)
```

...loads the whole JSON file into a module-private dict once, and every
non-secret constant is then resolved through one small helper
(`config/settings.py:27-30`):

```python
def _setting(key: str, default):
    env_value = os.getenv(key.upper())
    return env_value if env_value is not None else _file_config.get(key, default)
```

So for any non-secret setting, the precedence is: **env var (if set) >
`config.json`'s value > the hardcoded Python default**. This lets
`config.json` be the normal, committed source of truth, while still
allowing a one-off override — e.g. `LLM_PROVIDER=mock python main.py` —
without editing the committed file. Secrets (`OPENAI_API_KEY`,
`GEMINI_API_KEY`/`GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`) skip `_setting()`
entirely and call `os.getenv()` directly (`config/settings.py:49,51,53`) —
there is no secrets-in-`config.json` path, by design, since that file is
meant to be committed.

In this app, the first import of `config` is forced before `main()`'s body
runs at all, because `main.py:15` does:

```python
from src.config import settings as config
```

...and `pipeline/workflow.py` (`pipeline/workflow.py:22`) and
`components/document_loader.py` (`components/document_loader.py:9`) both
import `config` themselves as part of being imported. Net effect: **both
`.env` and `config.json` are read and frozen into `config`'s constants
before logging is configured and before the `data/` folder is touched.**

Practical implications:

- Editing `.env` *or* `config.json` *while `main.py` is running* has no
  effect — the values are already baked into `config`'s module attributes
  (plain `str`/`Path`/`int`, not a live lookup).
- `MAX_WORKERS`'s value is baked in even more subtly: `pipeline/workflow.py:84`
  uses `max_workers: int = config.MAX_WORKERS` as a **default argument
  value**, which Python evaluates once, when `workflow.py` is first
  imported (i.e. at the same process-startup moment as everything else
  above). Passing `max_workers=` explicitly to `run_batch()` is the only
  way to override it at runtime without re-importing the module.
- **There is no `--data-dir` CLI flag.** `main.py:40,42` both read
  `config.DATA_DIR` directly — the input folder is intentionally fixed to
  `data/` (or whatever `config.json`'s `data_dir` says), not an
  operator-supplied path. This is a batch job over one designated drop
  folder, not a general-purpose document processor.
- `ensure_directories()` (`config/settings.py:63`) is a function, not a
  module-level statement — directories are only actually created when
  something calls it explicitly (`main.py:36`). Importing `config` alone
  creates nothing on disk.
- `BASE_DIR = Path(__file__).resolve().parent.parent.parent`
  (`config/settings.py:20`) needs exactly three `.parent` hops to reach the
  project root from `src/config/settings.py` (file → `config/` → `src/` →
  project root). This is the line the package restructuring broke and then
  fixed — see §0. `CONFIG_PATH` (`config/settings.py:21`), by contrast,
  only needs one `.parent` — it points at a sibling file in the same
  `config/` directory, not at the project root.
- `str(_setting("llm_provider", "mock")).lower()` wraps the result in
  `str(...)` before `.lower()` (`config/settings.py:48`) because
  `_setting()` can return either a JSON string (already a `str`) or an env
  var (always a `str` too) — the explicit `str()` is defensive in case a
  future `config.json` edit accidentally writes a non-string JSON value
  (e.g. a bare `true`/`false` without quotes) for that key.

### 3.2 Variable-by-variable reference

| Constant | Source | Default (Python fallback) | Type | Used in (file:line) | Purpose |
|---|---|---|---|---|---|
| `BASE_DIR` | — (derived) | `Path(__file__).resolve().parent.parent.parent` | `Path` | `config/settings.py:20` only | Anchor for every other default path; never imported elsewhere |
| `CONFIG_PATH` | — (derived) | `Path(__file__).resolve().parent / "config.json"` | `Path` | `config/settings.py:21,23-24` only | Where the non-secret config file is read from |
| `DATA_DIR` | `config.json`'s `data_dir`, env `DATA_DIR` overrides | `BASE_DIR/data` | `Path` | `main.py:40,42` (passed directly to `load_all_documents`) · `components/document_loader.py:60` (default `folder` arg, redundant now that the caller always passes it explicitly) | Folder scanned for input complaints — the sole input source, no CLI override |
| `OUTPUT_DIR` | `config.json`'s `output_dir`, env `OUTPUT_DIR` overrides | `BASE_DIR/output` | `Path` | `config/settings.py:34-38` (derives the three subfolders + final report path) · `main.py:97` (log message) · `config.ensure_directories()` | Root of all generated output |
| `STRUCTURED_DATA_DIR` | — (derived) | `OUTPUT_DIR/structured_data` | `Path` | `pipeline/report.py` → `save_case_outputs()` | Where each case's extraction JSON is written |
| `CUSTOMER_EMAILS_DIR` | — (derived) | `OUTPUT_DIR/customer_emails` | `Path` | `pipeline/report.py` → `save_case_outputs()` | Where each case's email `.txt` is written |
| `CASE_SUMMARIES_DIR` | — (derived) | `OUTPUT_DIR/case_summaries` | `Path` | `pipeline/report.py` → `save_case_outputs()` | Where each case's summary `.txt` is written |
| `FINAL_REPORT_PATH` | — (derived) | `OUTPUT_DIR/final_report.csv` | `Path` | `pipeline/report.py` → `build_final_report()` default `report_path` arg | Consolidated CSV output location |
| `LOG_DIR` | `config.json`'s `log_dir`, env `LOG_DIR` overrides | `BASE_DIR/logs` | `Path` | `main.py:22,27` (`setup_logging`) | Where `app.log` is written |
| `SUPPORTED_EXTENSIONS` | — (hardcoded) | `{".txt", ".pdf", ".docx"}` | `set[str]` | `components/document_loader.py` → `load_all_documents()` | File-type filter during ingestion |
| `LLM_PROVIDER` | `config.json`'s `llm_provider`, env `LLM_PROVIDER` overrides | `"mock"` | `str` (lowercased) | `components/llm_client.py:311-325` (`get_provider` — dormant mock special-case at `312-319`, registry lookup at `321-324`) · `main.py:57` (log message) | Selects `OpenAIProvider` / `GeminiProvider` / `AnthropicProvider`; `"mock"` currently raises the generic "Unknown LLM_PROVIDER" error, since both `MockLLMProvider` and its dedicated error message are commented out (§1.1) |
| `OPENAI_API_KEY` | **Secret** — env `OPENAI_API_KEY` only, never `config.json` | `None` | `str \| None` | `components/llm_client.py:OpenAIProvider.__init__` (`254-255`) | Auth for `ChatOpenAI`; raises if missing and provider = openai |
| `OPENAI_MODEL` | `config.json`'s `openai_model`, env `OPENAI_MODEL` overrides | `"gpt-4o-mini"` | `str` | `components/llm_client.py:OpenAIProvider.__init__` | Model name passed to `ChatOpenAI(model=...)` |
| `GEMINI_API_KEY` | **Secret** — env `GEMINI_API_KEY` *or* `GOOGLE_API_KEY` (fallback, `config/settings.py:51`), never `config.json` | `None` | `str \| None` | `components/llm_client.py:GeminiProvider.__init__` (`270-271`) | Auth for `ChatGoogleGenerativeAI`; raises if both are unset and provider = gemini. `GOOGLE_API_KEY` is accepted because that's the name Google AI Studio tells users to set — a real key starts with `AIza` (not `Alza`; capital "I" vs lowercase "l" is a real copy-paste trap, confirmed by an actual `API_KEY_INVALID` failure during testing) |
| `GEMINI_MODEL` | `config.json`'s `gemini_model`, env `GEMINI_MODEL` overrides | `"gemini-1.5-flash"` | `str` | `components/llm_client.py:GeminiProvider.__init__` | Model name passed to `ChatGoogleGenerativeAI(model=...)` |
| `ANTHROPIC_API_KEY` | **Secret** — env `ANTHROPIC_API_KEY` only, never `config.json` | `None` | `str \| None` | `components/llm_client.py:AnthropicProvider.__init__` (`286-287`) | Auth for `ChatAnthropic`; raises if missing and provider = anthropic. A real key starts with `sk-ant-` |
| `ANTHROPIC_MODEL` | `config.json`'s `anthropic_model`, env `ANTHROPIC_MODEL` overrides | `"claude-haiku-4-5-20251001"` | `str` | `components/llm_client.py:AnthropicProvider.__init__` | Model name passed to `ChatAnthropic(model=...)` |
| `MAX_WORKERS` | `config.json`'s `max_workers`, env `MAX_WORKERS` overrides | `4` | `int` | defined/clamped `config/settings.py:56-60` · consumed as default arg `pipeline/workflow.py:84` (`run_batch`) | Thread-pool width for batch-level (cross-document) concurrency |

The "Default" column is the Python-level fallback used only if a key is
*removed* from `config.json` entirely (or the whole file is deleted) — it
is not necessarily what the currently-committed `config.json` holds. Check
`src/config/config.json` directly for the live values actually in effect.

### 3.3 Provider-specific config is lazily validated, not at import time

`config/settings.py` itself never raises if `OPENAI_API_KEY`/
`GEMINI_API_KEY`/`ANTHROPIC_API_KEY` are missing — it happily stores `None`.
The check only happens inside `OpenAIProvider.__init__` /
`GeminiProvider.__init__` / `AnthropicProvider.__init__`
(`components/llm_client.py:254-255`, `270-271`, `286-287`), which only runs
when `get_provider()` instantiates that specific class. This means:

- Running with `LLM_PROVIDER` unset or `mock` never touches any of the
  three real-provider API keys either — `_PROVIDER_REGISTRY.get("mock")`
  (`components/llm_client.py:321`) simply returns `None` since `"mock"`
  isn't a registered key right now, so `get_provider()` raises
  `ValueError` (`components/llm_client.py:323`) before any provider
  `__init__` runs. (A dormant special case for exactly this condition
  still exists in commented-out code at `components/llm_client.py:312-319`
  — see §1.1 — but it is not currently active.)
- Setting `LLM_PROVIDER=openai` with no `OPENAI_API_KEY` (or `gemini`/
  `anthropic` with their respective keys missing) fails fast with a clear
  `RuntimeError`, but only at the point `get_provider()` is called in
  `main()` (`main.py:60`) — and, since `main.py:59-63` wraps that call, it
  surfaces as one clean log line + `exit 1` instead of a traceback, not at
  process startup / import time either way.

---

## 4. Data contracts that flow through the pipeline

```mermaid
classDiagram
    class LoadedDocument {
        path : Path
        text : str
    }
    class ComplaintExtraction {
        customer_name : str
        email : str | None
        phone_number : str | None
        complaint_category : str
        issue_description : str
        resolution_provided : str | None
        is_complaint : YesNo
        escalation_required : YesNo
        supporting_document_available : YesNo
        overall_case_status : CaseStatus
    }
    class CaseRecord {
        source_file : str
        extraction : ComplaintExtraction
        customer_email_text : str
        case_summary_text : str
        processing_errors : list~str~
    }
    class YesNo {
        <<enum>>
        YES
        NO
    }
    class CaseStatus {
        <<enum>>
        OPEN
        IN_PROGRESS
        RESOLVED
        ESCALATED
        CLOSED
    }
    LoadedDocument --> ComplaintExtraction : consumed by extraction.extract_case_data()
    CaseRecord --> ComplaintExtraction
    ComplaintExtraction --> YesNo
    ComplaintExtraction --> CaseStatus
```

Both schemas live in `src/models/schemas.py`: `ComplaintExtraction` at
lines 21-33, `CaseRecord` at lines 36-43, `YesNo`/`CaseStatus` enums at
8-10/13-18. `ComplaintExtraction` is the single hand-off point in the whole
pipeline: every downstream consumer (`email_generator`, `summary_generator`,
`report`) reads *only* this validated object — never the raw document text
and never a raw LLM string — which is what keeps the generation steps from
being able to invent fields that extraction didn't find.

---

## 5. Error Handling Paths (`main.py`)

Every stage of `main()` (`main.py:33-98`) is wrapped at the narrowest scope
that can give a meaningful message, rather than one blanket `try/except`
around the whole function:

```mermaid
flowchart TD
    A[main.py:33  main start] --> B["load_all_documents(config.DATA_DIR)\nmain.py:41-45"]
    B -- DocumentLoadError\nfolder missing --> B1["log error\nreturn 1"]
    B -- ok --> C{documents empty?\nmain.py:50}
    C -- yes --> C1["log error\nreturn 1"]
    C -- no --> D["get_provider()\nmain.py:59-63"]
    D -- RuntimeError\nmock disabled / missing API key --> D1["log error\nreturn 1"]
    D -- ValueError\nunrecognized LLM_PROVIDER --> D1
    D -- ok --> E["workflow.run_batch()\nmain.py:66"]
    E --> F["for record in records:\nsave_case_outputs()\nmain.py:71-76"]
    F -- OSError per record --> F1["save_errors += 1\nlog, continue loop"]
    F -- ok --> G["build_final_report()\nmain.py:78-82"]
    G -- OSError --> G1["log error\nreturn 1"]
    G -- ok --> H["log summary\nreturn 0"]

    I["__main__ block\nmain.py:101-110"] -.wraps main..-> A
    I -- KeyboardInterrupt --> I1[exit 130]
    I -- any other Exception --> I2["logger.exception(...)\nexit 2"]
```

| Exception type | Raised by | Caught at | Effect |
|---|---|---|---|
| `DocumentLoadError` | `document_loader.load_all_documents()` when `config.DATA_DIR` doesn't exist | `main.py:43` | `return 1` |
| *(none — empty list, not an exception)* | `load_all_documents()` returns `([], [])` when no eligible files | `main.py:50` | `return 1` |
| `RuntimeError` *(dormant — see §1.1)* | A commented-out special case in `get_provider()` (`components/llm_client.py:312-319`) would raise this for `LLM_PROVIDER` unset/`mock` with a specific "no provider available" message, if uncommented. **Not active right now** — `mock` currently falls through to the generic `ValueError` row below instead | — | — |
| `RuntimeError` | `OpenAIProvider.__init__`/`GeminiProvider.__init__`/`AnthropicProvider.__init__` on missing API key, or any real provider's `extract_structured()` on an empty/unparseable LLM response | `main.py:61` (init only — a bad extraction response is caught instead at `pipeline/workflow.py:50-54`, scoped to that one document) | `return 1` (init) / document excluded from report (bad extraction) |
| `ValueError` | `llm_client.get_provider()` on `LLM_PROVIDER` unset, `mock`, or any other value not in `_PROVIDER_REGISTRY` — e.g. `Unknown LLM_PROVIDER: mock` | `main.py:61` | `return 1` |
| `OSError` | `report.save_case_outputs()` — disk/permission failure writing one case's files | `main.py:74` | that record's write is skipped, `save_errors` incremented, loop continues |
| `OSError` | `report.build_final_report()` — disk/permission failure writing the CSV | `main.py:80` | `return 1` |
| `KeyboardInterrupt` | user `Ctrl-C` | `main.py:104` | `exit 130` |
| `Exception` (anything else) | any unanticipated bug | `main.py:107` | logged with full traceback via `logger.exception`, `exit 2` |

Two categories of failure are deliberately **not** exceptions reaching
`main.py` at all — they're folded into return values so one bad input never
stops the batch:

- A single corrupt/unreadable file during ingestion
  (`components/document_loader.py:77-83`) is caught internally and
  reported as a string in `load_errors`.
- A single document whose email/summary generation fails
  (`_safe_generation_step()`, `pipeline/workflow.py:33-41`) still produces
  a `CaseRecord`; the failure is recorded in `CaseRecord.processing_errors`
  and surfaced in `final_report.csv`'s `processing_errors` column, not
  raised.
