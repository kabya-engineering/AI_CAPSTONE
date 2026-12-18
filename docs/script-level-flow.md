# Script-Level Flow: Ingestion → Extraction → Response → Summary

Maps the four functional-requirement stages of this project to the exact
function/file/line that implements each one, and calls out precisely where
an LLM is invoked versus where a stage is pure code (no model call). Line
numbers are verified against the current state of `src/`, which uses real
LCEL chains (`prompt | llm | parser`, invoked via `.invoke(...)`) for every
real-provider LLM call, and LangChain's `RunnableParallel` (not a manual
`ThreadPoolExecutor`) for the per-document email/summary concurrency — see
`docs/low-level-flow.md` §1.2–1.4 for the full architecture writeup.

---

## 1. Document Ingestion — no LLM involved

```
main.py:42           documents, load_errors = load_all_documents(config.DATA_DIR)
  └─ components/document_loader.py:60   load_all_documents(folder)
       └─ components/document_loader.py:77-83   loop over sorted eligible files
            └─ components/document_loader.py:42   load_document(path)
                 └─ components/document_loader.py:24   _load_with_langchain(path)
                      ├─ :27  TextLoader(path).load()        — .txt
                      ├─ :29  PyPDFLoader(path).load()       — .pdf
                      └─ :31  Docx2txtLoader(path).load()    — .docx
                 → components/document_loader.py:38-39   join page_content → single string
            → components/document_loader.py:57   return LoadedDocument(path, text)
```

**Why no LLM here:** this is pure file parsing — pulling raw text out of a
PDF/DOCX/TXT via LangChain document loaders. There's nothing to "understand"
yet; the text is still unstructured prose at this point. A corrupt or
unreadable file is caught here (`components/document_loader.py:77-83`) and
skipped with a logged warning — it never reaches extraction.

---

## 2. Structured Information Extraction — 1st LLM call per document

```
pipeline/workflow.py:51       extraction = extract_case_data(provider, document.text)
  └─ pipeline/extraction.py:11   extract_case_data(provider, document_text)
       └─ pipeline/extraction.py:13   provider.extract_structured(document_text)   ← dispatches polymorphically
            ├─ MOCK (commented out): components/llm_client.py:99   MockLLMProvider.extract_structured()   — regex only, no LLM
            └─ OPENAI/GEMINI/ANTHROPIC: components/llm_client.py:235-239  _LangChainChatProvider.extract_structured()
                                         → self._extraction_chain.invoke({"document_text": ...})   ← real LLM call
                                         (chain = EXTRACTION_PROMPT | structured_llm, built per-provider
                                          in __init__ at components/llm_client.py:258/274/290 — see low-level-flow.md §1.3)
```

**MOCK is currently commented out** (`components/llm_client.py:75-80` has
the banner comment explaining how to restore it) — selecting `LLM_PROVIDER=mock`
now raises `ValueError: Unknown LLM_PROVIDER: mock` instead of dispatching
here (a more specific "no provider available" message exists in
`get_provider()` for exactly this case, but that special-case block is
itself currently commented out alongside `MockLLMProvider` — see
`docs/low-level-flow.md` §1.1). The MOCK row above describes what runs if
it's uncommented.

**Why the LLM is needed:** the complaint text is free-form prose with no
fixed format — you have to *infer* `complaint_category`,
`escalation_required`, `overall_case_status`, etc. from context and varied
phrasing. `structured_llm` is built at `components/llm_client.py:257` /
`:273` / `:289` via `.with_structured_output(ComplaintExtraction)`, which
forces the model to return a validated `ComplaintExtraction` object via
tool-calling instead of freeform text — composed into
`self._extraction_chain = EXTRACTION_PROMPT | structured_llm` right below
it, so the app never manually parses JSON out of a raw string response.

The mock provider's regex approximation of this step (now commented out,
see §2 above) is exactly where two real bugs were found and fixed during a
code review pass, before it was later disabled entirely:

- **Escalation detection** (`components/llm_client.py:130-140`) originally
  flagged `escalation_required=Yes` whenever the substring `"escalat"`
  appeared *anywhere* in the document — so "Escalation Information: **No**
  escalation required" was misread as requiring escalation.
- **Category classification** (`components/llm_client.py:112-118`)
  originally returned the first keyword match in a fixed dict order, so a
  document that merely mentioned "invoices" in passing was mis-tagged
  `Billing` instead of `Account Access`.

Both are concrete evidence that this step genuinely needs language
understanding, not pattern matching — the regex shortcuts were silently
wrong in ways an LLM reading the same sentence would not be.

---

## 3. Automated Response Generation — 2nd LLM call, runs concurrently with #4

```
pipeline/workflow.py:60-67    RunnableParallel(email=RunnableLambda(... generate_customer_email ...), summary=...).invoke(extraction)
  └─ pipeline/email_generator.py:18   generate_customer_email(provider, extraction)
       └─ pipeline/email_generator.py:19   user_prompt built from extraction.model_dump() as CASE_DATA_JSON
       └─ pipeline/email_generator.py:20   provider.generate_text(EMAIL_SYSTEM_PROMPT, user_prompt)   ← dispatches
            ├─ MOCK (commented out): components/llm_client.py:173 → :184 _template_email()   — f-string template, no LLM
            └─ OPENAI/GEMINI/ANTHROPIC: components/llm_client.py:241-243  _LangChainChatProvider.generate_text()
                                         → self._text_chain.invoke({"system_prompt": ..., "user_prompt": ...})   ← real LLM call
                                         (chain = TEXT_GENERATION_PROMPT | self._llm | RunnableLambda(_message_text))
```

**Why the LLM is needed:** turning structured facts into natural,
empathetic, professionally-worded prose is a generation task, not a lookup.
Observed directly during testing: the mock's templated email reads like a
form letter (`"Thank you for reaching out to us regarding {issue}."`),
while a real Claude Haiku run referenced the product by name and adapted
tone to the severity of the case — that is language generation, which a
fixed template cannot do regardless of how it's tuned.

---

## 4. Management Case Summary — 3rd LLM call, runs concurrently with #3

```
pipeline/workflow.py:64-66    summary=RunnableLambda(... generate_case_summary ...)   -- same RunnableParallel as #3
  └─ pipeline/summary_generator.py:19   generate_case_summary(provider, extraction)
       └─ pipeline/summary_generator.py:20   user_prompt built from extraction.model_dump()
       └─ pipeline/summary_generator.py:21   provider.generate_text(SUMMARY_SYSTEM_PROMPT, user_prompt)   ← dispatches
            ├─ MOCK (commented out): components/llm_client.py:173 → :201 _template_summary()   — if/else template, no LLM
            └─ OPENAI/GEMINI/ANTHROPIC: components/llm_client.py:241-243  _LangChainChatProvider.generate_text()
                                         → self._text_chain.invoke({"system_prompt": ..., "user_prompt": ...})   ← real LLM call
```

**Why the LLM is needed:** synthesizing a concise internal summary plus a
*recommended next action* (e.g. "escalate to senior support team" vs.
"continue standard process") requires judgment over the case facts, not
just restating them. The mock approximates this with a single
`if escalation == "Yes"` branch (`components/llm_client.py:200-204`) — a
fixed binary rule, not reasoning over the specific case.

**Note on 3 vs 4:** both route through the exact same
`provider.generate_text(system_prompt, user_prompt)` method, which for the
three real providers lives *once* in the shared `_LangChainChatProvider`
base class (`components/llm_client.py:241-243`) rather than being
duplicated per provider — they are differentiated only by which
system-prompt constant gets passed in (`EMAIL_SYSTEM_PROMPT` vs.
`SUMMARY_SYSTEM_PROMPT`, defined at `components/llm_client.py:38` and
`:44`). One generic text-generation entry point in the provider interface,
two call sites in the application.

---

## Orchestration tying it together

- `workflow.process_document()` (`pipeline/workflow.py:44-78`) is
  **sequential-then-parallel**: step 2 (extraction) must finish before
  steps 3/4 can start, since both read `extraction.*` fields — but 3 and 4
  run concurrently via a LangChain `RunnableParallel`
  (`pipeline/workflow.py:60-67`), since neither depends on the other's
  output. See `docs/low-level-flow.md` §1.4 for why `RunnableParallel`
  instead of a `ThreadPoolExecutor`, and how per-branch error isolation is
  preserved.
- `workflow.run_batch()` (`pipeline/workflow.py:81-116`) runs
  `process_document()` concurrently across every document in the batch,
  bounded by `config.MAX_WORKERS`, using a plain `ThreadPoolExecutor`
  (`pipeline/workflow.py:103`) — `RunnableParallel` is for the small, fixed
  email/summary pair, not a dynamically-sized batch of documents.
- **Call-count consequence:** a batch of *N* documents makes **3N** LLM
  calls when `LLM_PROVIDER` is `openai`/`gemini`/`anthropic` (1 extraction +
  1 email + 1 summary, per document). `LLM_PROVIDER=mock` would make
  **zero** LLM calls if `MockLLMProvider` were uncommented — as of now it
  instead raises a "no provider available" error before any document is
  processed (see §2). A 5-document batch — this project's sample data —
  therefore makes exactly 15 real LLM calls, which is what was observed
  across six separate real-provider runs (Gemini and Anthropic, including
  after the `RunnableParallel` rewrite and both iterations of the `tqdm`
  addition below — each re-verified end-to-end at 15/15 calls, 0 errors,
  11.0–11.97s).
- **Failure isolation:** if step 2 raises, the whole document is excluded
  from the batch (`pipeline/workflow.py:50-54`, caught again at
  `pipeline/workflow.py:105-113`). If step 3 or 4 raises,
  `_safe_generation_step()` (`pipeline/workflow.py:33-41`) catches it
  *inside* that branch and returns `{"text": "", "error": "..."}` instead
  of letting `RunnableParallel` abort the other branch — the document still
  produces a `CaseRecord` and the rest of the batch is unaffected either
  way. Verified directly: forcing one branch to fail left the other
  branch's result completely intact.
- **Progress visibility is per-document, not per-call.** A first version
  ticked a shared `tqdm` bar once per LLM call (`total=len(documents)*3`),
  needing a `threading.Lock` since both concurrency layers wrote to it — but
  it produced an uneven bar in practice (ticks arriving in bursts under real
  concurrency, not clean percentages). It was replaced with a single tick
  site inside `run_batch()`'s `as_completed` loop
  (`pipeline/workflow.py:105-113`), ticking once per *document* regardless
  of success/failure, with `total=len(documents)` (`pipeline/workflow.py:102`).
  This needs no lock at all — the tick only ever runs in the main thread —
  and gives a 5-document batch clean 20% steps instead of noisy call-level
  increments. Verified with an isolated test that the bar still reaches
  exactly `3/3` for a 3-document batch with one forced extraction failure.
