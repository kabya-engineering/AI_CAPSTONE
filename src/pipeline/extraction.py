"""Task 1 of the workflow: Document -> Structured Extraction."""

import logging

from src.components.llm_client import BaseLLMProvider
from src.models.schemas import ComplaintExtraction

logger = logging.getLogger(__name__)


def extract_case_data(provider: BaseLLMProvider, document_text: str) -> ComplaintExtraction:
    """Run structured extraction over a single document's text."""
    extraction = provider.extract_structured(document_text)
    logger.debug("Extracted structured data: %s", extraction.model_dump())
    return extraction
