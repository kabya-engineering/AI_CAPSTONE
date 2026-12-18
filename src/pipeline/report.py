"""Persists per-document outputs and builds the consolidated final_report.csv."""

import csv
import json
import logging
from pathlib import Path

from src.config.settings import CASE_SUMMARIES_DIR, CUSTOMER_EMAILS_DIR, FINAL_REPORT_PATH, STRUCTURED_DATA_DIR
from src.models.schemas import CaseRecord

logger = logging.getLogger(__name__)

_REPORT_COLUMNS = [
    "source_file",
    "customer_name",
    "email",
    "phone_number",
    "complaint_category",
    "issue_description",
    "resolution_provided",
    "is_complaint",
    "escalation_required",
    "supporting_document_available",
    "overall_case_status",
    "processing_errors",
]


def _stem(filename: str) -> str:
    return Path(filename).stem


def save_case_outputs(record: CaseRecord) -> None:
    """Write the structured JSON, customer email and case summary for one case."""
    stem = _stem(record.source_file)

    for directory in (STRUCTURED_DATA_DIR, CUSTOMER_EMAILS_DIR, CASE_SUMMARIES_DIR):
        directory.mkdir(parents=True, exist_ok=True)

    (STRUCTURED_DATA_DIR / f"{stem}.json").write_text(
        json.dumps(record.extraction.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    (CUSTOMER_EMAILS_DIR / f"{stem}.txt").write_text(record.customer_email_text, encoding="utf-8")
    (CASE_SUMMARIES_DIR / f"{stem}.txt").write_text(record.case_summary_text, encoding="utf-8")


def build_final_report(records: list[CaseRecord], report_path: Path = FINAL_REPORT_PATH) -> None:
    """Write a consolidated CSV summarizing every processed case."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_REPORT_COLUMNS)
        writer.writeheader()
        for record in records:
            row = record.extraction.model_dump(mode="json")
            row["source_file"] = record.source_file
            row["processing_errors"] = "; ".join(record.processing_errors)
            writer.writerow({col: row.get(col, "") for col in _REPORT_COLUMNS})

    logger.info("Wrote final report with %d rows to %s", len(records), report_path)
