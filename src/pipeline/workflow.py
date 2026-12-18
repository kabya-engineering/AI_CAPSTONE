"""Workflow orchestration for the complaint processing pipeline.

Demonstrates explicit multi-step orchestration rather than a single LLM call:

    Document --------------------> Structured Extraction
    Document/Extracted Data -----> Customer Email        \\  (run concurrently via
    Document/Extracted Data -----> Internal Case Summary  /  LangChain's RunnableParallel,
                                                               both depend only on extraction)

Documents in a batch are also processed concurrently (bounded by MAX_WORKERS,
via a plain ThreadPoolExecutor -- RunnableParallel is for the small, fixed
email/summary pair below, not for a dynamically-sized batch of documents),
since each document is fully independent of the others.
"""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from langchain_core.runnables import RunnableLambda, RunnableParallel
from tqdm import tqdm

from src.config import settings as config
from src.components.document_loader import LoadedDocument
from src.components.llm_client import BaseLLMProvider
from src.models.schemas import CaseRecord
from src.pipeline.email_generator import generate_customer_email
from src.pipeline.extraction import extract_case_data
from src.pipeline.summary_generator import generate_case_summary

logger = logging.getLogger(__name__)


def _safe_generation_step(label: str, task_fn, provider: BaseLLMProvider, extraction, document_name: str) -> dict:
    """Run one generation task, converting a failure into a result instead of
    an exception -- so one branch failing inside RunnableParallel can't take
    the other branch's already-succeeded result down with it."""
    try:
        return {"text": task_fn(provider, extraction), "error": None}
    except Exception as exc:  # noqa: BLE001
        logger.error("%s generation failed for %s: %s", label, document_name, exc)
        return {"text": "", "error": f"{label} generation failed: {exc}"}


def process_document(provider: BaseLLMProvider, document: LoadedDocument) -> CaseRecord:
    """Run the full 3-task workflow for a single document.

    File-level/LLM-level failures are captured in `processing_errors` instead
    of raising, so one bad document never aborts the whole batch.
    """
    try:
        extraction = extract_case_data(provider, document.text)
    except Exception as exc:  # noqa: BLE001
        logger.error("Extraction failed for %s: %s", document.path.name, exc)
        raise

    # Email generation and case-summary generation both depend only on the
    # extraction result, not on each other -> run them concurrently as a
    # LangChain chain: RunnableParallel fans one input (`extraction`) out to
    # both branches and runs them concurrently, collecting a dict of results.
    generation_step = RunnableParallel(
        email=RunnableLambda(
            lambda ex: _safe_generation_step("Email", generate_customer_email, provider, ex, document.path.name)
        ),
        summary=RunnableLambda(
            lambda ex: _safe_generation_step("Summary", generate_case_summary, provider, ex, document.path.name)
        ),
    )
    results = generation_step.invoke(extraction)

    errors = [r["error"] for r in (results["email"], results["summary"]) if r["error"]]

    return CaseRecord(
        source_file=document.path.name,
        extraction=extraction,
        customer_email_text=results["email"]["text"],
        case_summary_text=results["summary"]["text"],
        processing_errors=errors,
    )


def run_batch(
    provider: BaseLLMProvider,
    documents: list[LoadedDocument],
    max_workers: int = config.MAX_WORKERS,
) -> tuple[list[CaseRecord], list[str]]:
    """Process a batch of documents concurrently.

    Returns (case_records, batch_level_errors). A document that fails
    extraction entirely is reported in batch_level_errors and excluded from
    case_records, rather than crashing the run.

    Shows a tqdm progress bar ticking once per *document* fully processed
    (not per LLM call) -- so a 5-document batch advances in clean 20% steps
    (0% -> 20% -> 40% -> 60% -> 80% -> 100%) 
    """
    records: list[CaseRecord] = []
    batch_errors: list[str] = []

    with tqdm(total=len(documents), desc="Documents", unit="doc") as progress:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_to_doc = {pool.submit(process_document, provider, doc): doc for doc in documents}
            for future in as_completed(future_to_doc):
                doc = future_to_doc[future]
                try:
                    records.append(future.result())
                except Exception as exc:  # noqa: BLE001
                    logger.error("Document %s failed entirely: %s", doc.path.name, exc)
                    batch_errors.append(f"{doc.path.name}: {exc}")
                finally:
                    progress.update(1)

    records.sort(key=lambda r: r.source_file)
    return records, batch_errors
