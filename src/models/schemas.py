"""Pydantic schemas used across the complaint-processing workflow."""

from enum import Enum

from pydantic import BaseModel, Field, field_validator

# LLMs are inconsistent about how they represent "this field wasn't in the
# document" -- observed in practice: "", "Not provided in document", "None"
# (literal string), "N/A", etc. instead of an actual null. These normalize
# all of those down to a real None so downstream code (and final_report.csv)
# sees one consistent representation of "missing", not four different ones.

# email/phone_number are compact tokens (an address or a digit string never
# legitimately contains the word "unavailable"), so a substring match for a
# placeholder phrase anywhere in the value is a safe signal it's a filled-in
# "absent" note rather than real contact info.
_CONTACT_PLACEHOLDER_SUBSTRINGS = (
    "not provided",
    "not available",
    "not mentioned",
    "not applicable",
    "n/a",
    "unknown",
)

# resolution_provided is free-text prose, where words like "not available"
# can legitimately appear as real content (e.g. "a replacement was not
# available, so a refund was issued instead") -- only an exact whole-field
# match against a known placeholder phrase counts as "absent" here, never a
# substring, to avoid nulling out genuine sentences that happen to contain
# those words.
_PROSE_PLACEHOLDER_VALUES = {
    "none",
    "n/a",
    "na",
    "not provided",
    "not available",
    "not applicable",
    "not mentioned",
    "no resolution provided",
    "no resolution has been provided",
}


def _normalize_contact_field(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    lowered = text.lower()
    if lowered == "none" or any(p in lowered for p in _CONTACT_PLACEHOLDER_SUBSTRINGS):
        return None
    return text


def _normalize_prose_field(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.lower().rstrip(".") in _PROSE_PLACEHOLDER_VALUES:
        return None
    return text


class YesNo(str, Enum):
    YES = "Yes"
    NO = "No"


class CaseStatus(str, Enum):
    OPEN = "Open"
    IN_PROGRESS = "In Progress"
    RESOLVED = "Resolved"
    ESCALATED = "Escalated"
    CLOSED = "Closed"


class ComplaintExtraction(BaseModel):
    """Structured information extracted from a single complaint document."""

    customer_name: str = Field(description="Full name of the customer")
    email: str | None = Field(default=None, description="Customer email address, if present")
    phone_number: str | None = Field(default=None, description="Customer phone number, if present")
    complaint_category: str = Field(description="Short category, e.g. Billing, Product Defect, Delivery")
    issue_description: str = Field(description="One to three sentence description of the core issue")
    resolution_provided: str | None = Field(default=None, description="Resolution already offered to the customer, if any")
    is_complaint: YesNo = Field(description="Whether the document represents a genuine complaint")
    escalation_required: YesNo = Field(description="Whether the case needs escalation to a higher team")
    supporting_document_available: YesNo = Field(description="Whether the document references supporting attachments/evidence")
    overall_case_status: CaseStatus = Field(description="Current status of the case")

    @field_validator("email", "phone_number", mode="before")
    @classmethod
    def _blank_contact_to_none(cls, value: str | None) -> str | None:
        return _normalize_contact_field(value)

    @field_validator("resolution_provided", mode="before")
    @classmethod
    def _blank_resolution_to_none(cls, value: str | None) -> str | None:
        return _normalize_prose_field(value)


class CaseRecord(BaseModel):
    """Full processing result for one input document."""

    source_file: str
    extraction: ComplaintExtraction
    customer_email_text: str
    case_summary_text: str
    processing_errors: list[str] = Field(default_factory=list)
