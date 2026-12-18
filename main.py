"""CLI entry point for the AI Customer Complaint & Case Processing System.

Usage:
    python main.py      # batch-processes every eligible file in data/

The input folder is always config.DATA_DIR (the data/ folder) by design —
this is a batch job over a fixed drop folder, not a general-purpose file
processor.
"""

import logging
import sys
import time

from src.config import settings as config
from src.components.document_loader import DocumentLoadError, load_all_documents
from src.components.llm_client import get_provider
from src.pipeline import report, workflow


def setup_logging() -> None:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(config.LOG_DIR / "app.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def main() -> int:
    setup_logging()
    logger = logging.getLogger("main")
    config.ensure_directories()

    start = time.perf_counter()

    logger.info("Loading documents from %s", config.DATA_DIR)
    try:
        documents, load_errors = load_all_documents(config.DATA_DIR)
    except DocumentLoadError as exc:
        logger.error("Cannot start batch: %s", exc)
        return 1

    for err in load_errors:
        logger.warning("Ingestion error: %s", err)

    if not documents:
        logger.error("No eligible documents found in %s. Nothing to process.", config.DATA_DIR)
        return 1

    logger.info(
        "Loaded %d document(s). Initializing LLM provider '%s'...",
        len(documents),
        config.LLM_PROVIDER,
    )
    try:
        provider = get_provider()
    except (RuntimeError, ValueError) as exc:
        logger.error("Cannot initialize LLM provider '%s': %s", config.LLM_PROVIDER, exc)
        return 1

    logger.info("Running workflow (extraction -> email + summary) for each document...")
    records, batch_errors = workflow.run_batch(provider, documents)
    for err in batch_errors:
        logger.error("Batch error: %s", err)

    save_errors = 0
    for record in records:
        try:
            report.save_case_outputs(record)
        except OSError as exc:
            save_errors += 1
            logger.error("Failed to write outputs for %s: %s", record.source_file, exc)

    try:
        report.build_final_report(records)
    except OSError as exc:
        logger.error("Failed to write final_report.csv: %s", exc)
        return 1

    elapsed = time.perf_counter() - start
    escalations = sum(1 for r in records if r.extraction.escalation_required.value == "Yes")
    logger.info(
        "Done in %.2fs. Processed %d/%d documents successfully "
        "(%d failed ingestion, %d failed entirely, %d failed to write output, %d flagged for escalation).",
        elapsed,
        len(records),
        len(documents) + len(load_errors),
        len(load_errors),
        len(batch_errors),
        save_errors,
        escalations,
    )
    logger.info("Outputs written to %s", config.OUTPUT_DIR)
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except KeyboardInterrupt:
        logging.getLogger("main").warning("Interrupted by user.")
        exit_code = 130
    except Exception:  # noqa: BLE001 - last-resort guard so a bug surfaces as a clean log line
        logging.getLogger("main").exception("Unexpected failure during batch processing.")
        exit_code = 2
    raise SystemExit(exit_code)
