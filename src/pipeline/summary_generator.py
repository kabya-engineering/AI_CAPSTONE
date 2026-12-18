"""Task 3 of the workflow: Extracted Data -> Internal Management Case Summary."""

import json
import logging

from src.components.llm_client import SUMMARY_SYSTEM_PROMPT, BaseLLMProvider
from src.models.schemas import ComplaintExtraction

logger = logging.getLogger(__name__)

_USER_PROMPT_TEMPLATE = """Write a concise internal case summary for the support management
team using ONLY the case data below. Include: case overview, key issue, action
taken, current status, and recommended next action.

CASE_DATA_JSON: {case_json}
"""


def generate_case_summary(provider: BaseLLMProvider, extraction: ComplaintExtraction) -> str:
    user_prompt = _USER_PROMPT_TEMPLATE.format(case_json=json.dumps(extraction.model_dump(mode="json")))
    summary_text = provider.generate_text(SUMMARY_SYSTEM_PROMPT, user_prompt)
    logger.debug("Generated case summary (%d chars)", len(summary_text))
    return summary_text
