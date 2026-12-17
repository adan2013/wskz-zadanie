import json
import re
import smtplib
from contextlib import asynccontextmanager
from dataclasses import asdict
from threading import Lock
from time import monotonic
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import MODELS, OLLAMA, basal_threshold, routing_mode
from app.mail import SERVER, Delivery, submit
from app.model_init import tags
from app.routing import Result, route
from app.schemas import (
    ERRORS,
    MESSAGE_EXAMPLE,
    Live,
    Message,
    NotReady,
    Ready,
    Receipt,
    error_schema,
)

MESSAGES_PATH = "/api/v1/messages"


@asynccontextmanager
async def lifespan(app: FastAPI):
    mode = routing_mode()
    threshold = basal_threshold() if mode == "basal" else None
    # Before accepting traffic, check the selected protocol without contacting Mailpit.
    probe = Delivery(
        str(uuid4()),
        "probe@example.com",
        "Proszę o pomoc z drukarką na moim biurku",
        lambda mail: None,
    )
    with httpx.Client(base_url=OLLAMA) as client:
        result = route(client, probe, mode, threshold, budget=180)
        if result.error:
            raise RuntimeError(f"Startup probe failed: {result.error}")
        # FastAPI makes these resources available on each request's state.
        yield {"ollama": client, "mode": mode, "threshold": threshold, "slot": Lock()}


app = FastAPI(
    title="WSKZ Message Router",
    version="1.1.0",
    lifespan=lifespan,
    docs_url="/api/v1/docs",
    openapi_url="/api/v1/openapi.json",
    redoc_url=None,
    swagger_ui_oauth2_redirect_url=None,
)


def failure(request: Request, reason: str) -> JSONResponse:
    request.state.result.error = reason
    status, code = ERRORS[reason]
    return JSONResponse({"request_id": request.state.request_id, "code": code}, status_code=status)


@app.exception_handler(400)
@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return failure(request, "invalid_request")


@app.middleware("http")
async def submission(request: Request, call_next):
    if request.scope["path"] != MESSAGES_PATH or request.method != "POST":
        return await call_next(request)

    start = monotonic()
    state = request.state
    state.request_id = str(uuid4())
    state.result = Result()
    state.delivery = None
    content_type = request.headers.get("content-type", "")
    try:
        if re.fullmatch(
            r'application/json(?:\s*;\s*charset=(?:utf-8|"utf-8"))?', content_type, re.I
        ):
            response = await call_next(request)
        else:
            response = failure(request, "unsupported_media_type")
    except Exception:
        response = failure(request, "internal_error")

    log_submission(request, response.status_code, start)
    return response


def log_submission(request: Request, status: int, start: float) -> None:
    state = request.state
    attempted = bool(state.delivery and state.delivery.attempted)
    event = {
        "request_id": state.request_id,
        "strategy": state.mode,
        "model": MODELS[state.mode],
        **asdict(state.result),
        "threshold": state.threshold,
        "smtp_attempts": int(attempted),
        "delivery_status": (state.result.error or "accepted") if attempted else "skipped",
        "total_ms": round((monotonic() - start) * 1000, 2),
        "http_status": status,
    }
    print(json.dumps(event), flush=True)


@app.post(
    MESSAGES_PATH,
    response_model=Receipt,
    operation_id="routeMessage",
    summary="Submit a message",
    description="Each request is independent. Repeating a request can produce duplicate mail.",
    responses={status: error_schema(status) for status, _ in ERRORS.values()},
    openapi_extra={"requestBody": {"content": {"application/json": {"example": MESSAGE_EXAMPLE}}}},
)
def messages(request: Request, body: Message) -> Receipt | JSONResponse:
    state = request.state
    if not state.slot.acquire(blocking=False):
        return failure(request, "busy")
    try:
        state.delivery = Delivery(state.request_id, body.email, body.message, submit)
        # Keep the decision available to the logger even if delivery raises.
        route(state.ollama, state.delivery, state.mode, state.threshold, result=state.result)
        if state.result.error:
            return failure(request, state.result.error)
        return Receipt(request_id=state.request_id, status="accepted")
    finally:
        state.slot.release()


@app.get("/health/live", operation_id="liveness")
def live() -> Live:
    return Live(status="alive")


@app.get(
    "/health/ready",
    response_model=Ready,
    operation_id="readiness",
    responses={503: {"description": "Service unavailable", "model": NotReady}},
)
def ready(request: Request) -> Ready | JSONResponse:
    try:
        if MODELS[request.state.mode] in tags(request.state.ollama):
            with smtplib.SMTP(*SERVER, timeout=2, local_hostname="router.example.com") as smtp:
                if smtp.noop()[0] == 250:
                    return Ready(status="ready")
    except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError):
        pass
    return JSONResponse({"status": "not_ready"}, status_code=503)
