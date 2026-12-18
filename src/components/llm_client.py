"""LLM provider abstraction.

Supports interchangeable backends selected via the LLM_PROVIDER env var:

  - "openai":    real structured-output calls via LangChain's ChatOpenAI
  - "gemini":    real structured-output calls via LangChain's ChatGoogleGenerativeAI
  - "anthropic": real structured-output calls via LangChain's ChatAnthropic
  - "mock":      CURRENTLY COMMENTED OUT below (class + registry entry) so
                 every run goes through a real LLM call. Uncomment both to
                 restore the deterministic, offline, zero-cost/no-API-key
                 provider for testing without hitting any LLM.

All implement the same two methods, so the rest of the application
(workflow.py, extraction.py, ...) never needs to know which one is active.
"""

import json
import logging
import re
from abc import ABC, abstractmethod

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda

from src.config import settings as config
from src.models.schemas import CaseStatus, ComplaintExtraction, YesNo

logger = logging.getLogger(__name__)

EXTRACTION_SYSTEM_PROMPT = (
    "You are an assistant for a customer support operations team. "
    "Extract structured case information strictly from the provided complaint "
    "document. Never invent facts that are not present in the text. "
    "If an optional field (email, phone number, resolution) is not mentioned "
    "in the document, return null for it -- never a placeholder phrase like "
    "'not provided' or an empty string. For required fields, choose the most "
    "conservative value supported by the text."
)

EMAIL_SYSTEM_PROMPT = (
    "You write professional, empathetic customer support emails. "
    "Only use information present in the provided case data. "
    "Do not invent promises, dates or compensation that were not stated."
)

SUMMARY_SYSTEM_PROMPT = (
    "You write concise internal case summaries for support managers. "
    "Be factual and only use the provided case data."
)

# LCEL prompt templates shared by every real provider. Each
# concrete provider composes these into a `prompt | llm` / `prompt | llm |
# parser` Runnable chain in its own __init__, then calls chain.invoke(...).
EXTRACTION_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", EXTRACTION_SYSTEM_PROMPT),
        ("human", "Complaint document:\n\n{document_text}"),
    ]
)

TEXT_GENERATION_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", "{system_prompt}"),
        ("human", "{user_prompt}"),
    ]
)


class BaseLLMProvider(ABC):
    @abstractmethod
    def extract_structured(self, document_text: str) -> ComplaintExtraction: ...

    @abstractmethod
    def generate_text(self, system_prompt: str, user_prompt: str) -> str: ...


# MockLLMProvider is commented out so every run goes through a real LLM
# (openai/gemini/anthropic). UNCOMMENT this whole class + the "mock" line in
# _PROVIDER_REGISTRY below if you want to test the pipeline offline, for
# free, with no API key/network call (set LLM_PROVIDER=mock in .env to use
# it once uncommented).
#
# class MockLLMProvider(BaseLLMProvider):
#     """Offline, zero-cost provider used by default.
#
#     Uses straightforward heuristics over the document text instead of a
#     network call. This keeps `python main.py` runnable out of the box while
#     still exercising the full structured-extraction -> generation workflow.
#     """
#
#     _EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
#     _PHONE_RE = re.compile(r"(\+?\d[\d\-\s()]{7,}\d)")
#     _CATEGORY_KEYWORDS = {
#         "Billing": ["invoice", "charge", "billing", "refund", "payment"],
#         "Delivery": ["delivery", "shipment", "courier", "shipping", "late arriv"],
#         "Product Defect": ["defect", "broken", "damaged", "not working", "malfunction"],
#         "Account Access": ["login", "password", "account access", "locked out"],
#         "Service Quality": ["rude", "unprofessional", "poor service", "staff"],
#     }
#
#     def extract_structured(self, document_text: str) -> ComplaintExtraction:
#         text = document_text
#         lower = text.lower()
#
#         name_match = re.search(r"(?:customer name|name)\s*[:\-]\s*(.+)", text, re.IGNORECASE)
#         customer_name = name_match.group(1).strip().splitlines()[0] if name_match else "Unknown Customer"
#
#         email_match = self._EMAIL_RE.search(text)
#         email = email_match.group(0) if email_match else None
#
#         phone_match = self._PHONE_RE.search(text)
#         phone = phone_match.group(0).strip() if phone_match else None
#
#         category = "General"
#         best_score = 0
#         for cat, keywords in self._CATEGORY_KEYWORDS.items():
#             score = sum(lower.count(keyword) for keyword in keywords)
#             if score > best_score:
#                 best_score = score
#                 category = cat
#
#         issue_match = re.search(
#             r"(?:complaint description|issue details?|issue)\s*[:\-]\s*(.+)", text, re.IGNORECASE
#         )
#         issue_description = (
#             issue_match.group(1).strip().splitlines()[0] if issue_match else text.strip().splitlines()[0][:200]
#         )
#
#         resolution_match = re.search(r"resolution(?: provided)?\s*[:\-]\s*(.+)", text, re.IGNORECASE)
#         resolution_provided = resolution_match.group(1).strip().splitlines()[0] if resolution_match else None
#
#         escalation_match = re.search(r"escalation[^:\n]*[:\-]\s*(.+)", text, re.IGNORECASE)
#         if escalation_match:
#             escalation_text = escalation_match.group(1).lower()
#             escalation_required = (
#                 YesNo.YES
#                 if ("no escalation" not in escalation_text and "not required" not in escalation_text)
#                 and ("escalat" in escalation_text or "yes" in escalation_text)
#                 else YesNo.NO
#             )
#         else:
#             escalation_required = YesNo.NO
#
#         supporting_match = re.search(r"supporting (?:information|document)[^:\n]*[:\-]\s*(.+)", text, re.IGNORECASE)
#         supporting_document_available = (
#             YesNo.YES
#             if (supporting_match and not re.search(r"\bnone\b", supporting_match.group(1), re.IGNORECASE))
#             else YesNo.NO
#         )
#
#         is_complaint = YesNo.YES if any(
#             word in lower for word in ["complaint", "issue", "problem", "dissatisfied", "unhappy"]
#         ) else YesNo.NO
#
#         if resolution_provided and "pending" not in resolution_provided.lower():
#             status = CaseStatus.RESOLVED
#         elif escalation_required == YesNo.YES:
#             status = CaseStatus.ESCALATED
#         else:
#             status = CaseStatus.IN_PROGRESS
#
#         return ComplaintExtraction(
#             customer_name=customer_name,
#             email=email,
#             phone_number=phone,
#             complaint_category=category,
#             issue_description=issue_description,
#             resolution_provided=resolution_provided,
#             is_complaint=is_complaint,
#             escalation_required=escalation_required,
#             supporting_document_available=supporting_document_available,
#             overall_case_status=status,
#         )
#
#     def generate_text(self, system_prompt: str, user_prompt: str) -> str:
#         # Simple deterministic templating driven by the structured fields
#         # embedded (as JSON) inside the user prompt by the calling module.
#         match = re.search(r"CASE_DATA_JSON:\s*(\{.*\})", user_prompt, re.DOTALL)
#         data = json.loads(match.group(1)) if match else {}
#
#         if system_prompt == EMAIL_SYSTEM_PROMPT:
#             return self._template_email(data)
#         return self._template_summary(data)
#
#     @staticmethod
#     def _template_email(data: dict) -> str:
#         name = data.get("customer_name", "Customer")
#         issue = data.get("issue_description", "the issue you reported")
#         resolution = data.get("resolution_provided") or "is currently being reviewed by our team"
#         status = data.get("overall_case_status", "In Progress")
#         return (
#             f"Subject: Update on Your Recent Complaint\n\n"
#             f"Dear {name},\n\n"
#             f"Thank you for reaching out to us regarding {issue}. "
#             f"We understand this may have caused inconvenience, and we take your feedback seriously.\n\n"
#             f"Current status of your case: {status}.\n"
#             f"Resolution: {resolution}.\n\n"
#             f"If you have any further questions, please reply to this email and our team will be happy to assist.\n\n"
#             f"Kind regards,\nCustomer Support Team"
#         )
#
#     @staticmethod
#     def _template_summary(data: dict) -> str:
#         name = data.get("customer_name", "Unknown Customer")
#         category = data.get("complaint_category", "General")
#         issue = data.get("issue_description", "Not specified")
#         resolution = data.get("resolution_provided") or "No resolution recorded yet"
#         status = data.get("overall_case_status", "In Progress")
#         escalation = data.get("escalation_required", "No")
#         next_action = (
#             "Escalate to senior support team for immediate review."
#             if escalation == "Yes"
#             else "Continue standard resolution process and follow up with customer."
#         )
#         return (
#             f"Case Overview: Complaint from {name} categorized under '{category}'.\n"
#             f"Key Issue: {issue}\n"
#             f"Action Taken: {resolution}\n"
#             f"Current Status: {status}\n"
#             f"Recommended Next Action: {next_action}"
#         )


class _LangChainChatProvider(BaseLLMProvider):
    """Shared implementation for every provider backed by a LangChain chat model.

    Each concrete subclass's __init__ only needs to build `self._llm` and
    then compose the two LCEL chains below -- both are real `prompt | llm`
    Runnable pipelines invoked via `.invoke(...)`, not manual message lists:

        self._extraction_chain = EXTRACTION_PROMPT | structured_llm
        self._text_chain       = TEXT_GENERATION_PROMPT | self._llm | RunnableLambda(_message_text)
    """

    _provider_label = "LLM"

    def extract_structured(self, document_text: str) -> ComplaintExtraction:
        result = self._extraction_chain.invoke({"document_text": document_text})
        if result is None:
            raise RuntimeError(f"{self._provider_label} did not return structured output (empty response)")
        return result

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        text = self._text_chain.invoke({"system_prompt": system_prompt, "user_prompt": user_prompt})
        return text.strip()


class OpenAIProvider(_LangChainChatProvider):
    """LLM calls go through LangChain's ChatOpenAI wrapper, not the raw OpenAI SDK."""

    _provider_label = "OpenAI"

    def __init__(self) -> None:
        from langchain_openai import ChatOpenAI

        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY is not set but LLM_PROVIDER=openai")
        self._llm = ChatOpenAI(model=config.OPENAI_MODEL, api_key=config.OPENAI_API_KEY)
        structured_llm = self._llm.with_structured_output(ComplaintExtraction)
        self._extraction_chain = EXTRACTION_PROMPT | structured_llm
        self._text_chain = TEXT_GENERATION_PROMPT | self._llm | RunnableLambda(_message_text)


class GeminiProvider(_LangChainChatProvider):
    """LLM calls go through LangChain's ChatGoogleGenerativeAI wrapper."""

    _provider_label = "Gemini"

    def __init__(self) -> None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not set but LLM_PROVIDER=gemini")
        self._llm = ChatGoogleGenerativeAI(model=config.GEMINI_MODEL, google_api_key=config.GEMINI_API_KEY)
        structured_llm = self._llm.with_structured_output(ComplaintExtraction)
        self._extraction_chain = EXTRACTION_PROMPT | structured_llm
        self._text_chain = TEXT_GENERATION_PROMPT | self._llm | RunnableLambda(_message_text)


class AnthropicProvider(_LangChainChatProvider):
    """LLM calls go through LangChain's ChatAnthropic wrapper."""

    _provider_label = "Anthropic"

    def __init__(self) -> None:
        from langchain_anthropic import ChatAnthropic

        if not config.ANTHROPIC_API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY is not set but LLM_PROVIDER=anthropic")
        self._llm = ChatAnthropic(model=config.ANTHROPIC_MODEL, api_key=config.ANTHROPIC_API_KEY)
        structured_llm = self._llm.with_structured_output(ComplaintExtraction)
        self._extraction_chain = EXTRACTION_PROMPT | structured_llm
        self._text_chain = TEXT_GENERATION_PROMPT | self._llm | RunnableLambda(_message_text)


def _message_text(response) -> str:
    """LangChain chat responses are usually response.content: str, but some
    providers (e.g. Gemini) can return a list of content parts instead."""
    content = response.content
    if isinstance(content, str):
        return content
    return "".join(part if isinstance(part, str) else part.get("text", "") for part in content)


_PROVIDER_REGISTRY = {
    # "mock": MockLLMProvider,  # uncomment along with the class above to re-enable offline/no-API-key testing
    "openai": OpenAIProvider,
    "gemini": GeminiProvider,
    "anthropic": AnthropicProvider,
}


def get_provider() -> BaseLLMProvider:
    # if config.LLM_PROVIDER == "mock":
    #     raise RuntimeError(
    #         "No LLM provider available: LLM_PROVIDER is 'mock' (the default when it's unset), "
    #         "but MockLLMProvider is currently commented out in src/components/llm_client.py. Set "
    #         "LLM_PROVIDER to 'openai', 'gemini', or 'anthropic' in .env along with the matching "
    #         "API key, or uncomment MockLLMProvider (and its _PROVIDER_REGISTRY entry) in "
    #         "src/components/llm_client.py to restore free offline testing."
    #     )

    provider_cls = _PROVIDER_REGISTRY.get(config.LLM_PROVIDER)
    if provider_cls is None:
        raise ValueError(f"Unknown LLM_PROVIDER: {config.LLM_PROVIDER}")
    logger.info("Using LLM provider: %s", config.LLM_PROVIDER)
    return provider_cls()
