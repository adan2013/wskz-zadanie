"""Public request and response models, validation and OpenAPI examples."""

import re
from typing import Literal
from uuid import UUID

from email_validator import validate_email
from pydantic import BaseModel, ConfigDict, Field, field_validator

MESSAGE_EXAMPLE = {"email": "jan.nowak@example.com", "message": "Nie działa mi komputer"}


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    email: str = Field(
        max_length=254,
        json_schema_extra={
            "format": "email",
            "pattern": "^[^@]+@[^@]+$",
            "not": {"pattern": "[^!-~]|[<>,]"},
        },
    )
    message: str = Field(
        min_length=1,
        max_length=2000,
        pattern=r"\S",
        json_schema_extra={"not": {"pattern": r"\u0000"}},
    )

    @field_validator("email")
    @classmethod
    def mailbox(cls, value):
        if not re.fullmatch(r"[!-~]+", value):
            raise ValueError("Invalid mailbox")
        validate_email(value, check_deliverability=False, allow_smtputf8=False)
        return value

    @field_validator("message")
    @classmethod
    def text(cls, value):
        if "\0" in value or not value.strip():
            raise ValueError("Invalid text")
        return value


class Live(BaseModel, extra="forbid"):
    status: Literal["alive"]


class Ready(BaseModel, extra="forbid"):
    status: Literal["ready"]


class NotReady(BaseModel, extra="forbid"):
    status: Literal["not_ready"]


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    status: Literal["accepted"]


# Only these codes can cross the caller boundary.
ERRORS = {
    "unsupported_media_type": (415, "unsupported_media_type"),
    "invalid_request": (422, "invalid_request"),
    "busy": (503, "service_unavailable"),
    "not_ready": (503, "service_unavailable"),
    "decision_timeout": (504, "request_timeout"),
    "model_error": (502, "submission_failed"),
    "invalid_decision": (502, "submission_failed"),
    "smtp_rejected": (502, "submission_failed"),
    "delivery_unknown": (502, "delivery_unknown"),
    "internal_error": (500, "internal_error"),
}


def error_schema(status):
    codes = sorted({code for http, code in ERRORS.values() if http == status})
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["request_id", "code"],
        "properties": {
            "request_id": {"type": "string", "format": "uuid"},
            "code": {"type": "string", "enum": codes},
        },
    }
    return {"content": {"application/json": {"schema": schema}}}
