"""Task 2 of the workflow: Extracted Data -> Customer Response Email."""

import json
import logging

from src.components.llm_client import EMAIL_SYSTEM_PROMPT, BaseLLMProvider
from src.models.schemas import ComplaintExtraction

logger = logging.getLogger(__name__)

_USER_PROMPT_TEMPLATE = """Write a professional customer response email using ONLY the case
data below. Do not invent information that is not present in the data.

CASE_DATA_JSON: {case_json}
"""


def generate_customer_email(provider: BaseLLMProvider, extraction: ComplaintExtraction) -> str:
    user_prompt = _USER_PROMPT_TEMPLATE.format(case_json=json.dumps(extraction.model_dump(mode="json")))
    email_text = provider.generate_text(EMAIL_SYSTEM_PROMPT, user_prompt)
    logger.debug("Generated customer email (%d chars)", len(email_text))
    return email_text
