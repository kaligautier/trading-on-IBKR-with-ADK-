"""Operator API: list suggestions, add approved tickers, approve or reject."""

import base64
import binascii
import hmac
import json
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError

from app.config.settings import Settings
from app.repository import (
    Status,
    Suggestion,
    SuggestionNotFoundError,
    SuggestionRepository,
    create_engine,
)

LOGGER = logging.getLogger("momentum_admin_api")
# Same rule as the ticker_suggestions.symbol CHECK constraint.
SYMBOL = re.compile(r"^[A-Z0-9^][A-Z0-9.^=_-]{0,31}$")
LOCAL_OPERATOR = "local-operator"


class TickerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=32)
    reason: str = Field(default="Added by an operator", max_length=500)

    @field_validator("symbol")
    @classmethod
    def canonical_symbol(cls, value: str) -> str:
        value = value.strip().upper()
        if not SYMBOL.fullmatch(value):
            raise ValueError("Use a ticker such as AAPL, BRK.B or ^NDX")
        return value


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="", max_length=500)


class SuggestionResponse(BaseModel):
    id: UUID
    symbol: str
    reason: str
    status: str
    source: str
    created_at: datetime
    reviewed_at: datetime | None
    reviewed_by: str | None
    review_reason: str | None


def _response(value: Suggestion) -> SuggestionResponse:
    return SuggestionResponse(**value.__dict__)


def _jwt_email(token: str) -> str | None:
    """Read the email of a token Cloud Run IAM has already verified."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (binascii.Error, ValueError):
        return None
    email = claims.get("email") if isinstance(claims, dict) else None
    if not isinstance(email, str) or len(email) > 255 or "@" not in email:
        return None
    return email


def reviewer(request: Request) -> str:
    """Return the operator identity, or refuse the request."""
    settings: Settings = request.app.state.settings
    credential = request.headers.get("authorization", "")
    if settings.AUTH_MODE == "cloud_run":
        # When both are sent, Cloud Run verifies only this one and passes
        # Authorization through unchecked: never take an identity from that.
        credential = request.headers.get("x-serverless-authorization", credential)
    scheme, _, token = credential.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Bearer credential required")
    if settings.AUTH_MODE == "token":
        expected = settings.API_TOKEN.get_secret_value()
        if not hmac.compare_digest(token.encode(), expected.encode()):
            raise HTTPException(401, "Invalid credential")
        return LOCAL_OPERATOR
    email = _jwt_email(token)
    if email is None:
        raise HTTPException(403, "The identity token carries no email")
    return email


Reviewer = Annotated[str, Depends(reviewer)]


def repository(request: Request) -> SuggestionRepository:
    repo: SuggestionRepository = request.app.state.repository
    return repo


Repository = Annotated[SuggestionRepository, Depends(repository)]


router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(repo: Repository) -> dict[str, str]:
    await repo.ping()
    return {"status": "ready"}


@router.get("/v1/suggestions")
async def list_suggestions(
    _: Reviewer,
    repo: Repository,
    status: Literal["pending", "approved", "rejected", "all"] = "pending",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[SuggestionResponse]:
    selected: Status | None = None if status == "all" else status
    return [_response(item) for item in await repo.list(selected, limit)]


@router.post("/v1/tickers", status_code=201)
async def add_ticker(
    payload: TickerRequest, who: Reviewer, repo: Repository, response: Response
) -> SuggestionResponse:
    """Add an approved ticker, or approve the suggestion already made for it."""
    value, created = await repo.add_approved(payload.symbol, payload.reason, who)
    if not created:
        response.status_code = 200
    return _response(value)


async def _review(
    suggestion_id: UUID,
    status: Status,
    reason: str,
    who: str,
    repo: SuggestionRepository,
) -> SuggestionResponse:
    try:
        return _response(await repo.review(suggestion_id, status, reason, who))
    except SuggestionNotFoundError:
        raise HTTPException(404, "Suggestion not found") from None


@router.post("/v1/suggestions/{suggestion_id}/approve")
async def approve(
    suggestion_id: UUID, who: Reviewer, repo: Repository, payload: ReviewRequest
) -> SuggestionResponse:
    return await _review(suggestion_id, "approved", payload.reason, who, repo)


@router.post("/v1/suggestions/{suggestion_id}/reject")
async def reject(
    suggestion_id: UUID, who: Reviewer, repo: Repository, payload: ReviewRequest
) -> SuggestionResponse:
    if not payload.reason.strip():
        raise HTTPException(422, "Give a reason for the rejection")
    return await _review(suggestion_id, "rejected", payload.reason, who, repo)


async def storage_error(_: Request, error: Exception) -> Response:
    # Never echo SQL, parameters or credentials.
    LOGGER.error("storage error: %s", type(error).__name__)
    return Response(
        '{"detail":"Storage unavailable"}',
        status_code=503,
        media_type="application/json",
    )


def create_app(
    settings: Settings | None = None, repo: SuggestionRepository | None = None
) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if repo is not None:
            app.state.repository = repo
            yield
            return
        engine = create_engine(config)
        app.state.repository = SuggestionRepository(engine)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title="Momentum admin API",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = config
    app.add_exception_handler(SQLAlchemyError, storage_error)
    app.include_router(router)
    return app
