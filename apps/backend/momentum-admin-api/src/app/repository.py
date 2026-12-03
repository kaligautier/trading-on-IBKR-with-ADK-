"""Suggestion review storage through one bounded, verified-TLS connection."""

import hashlib
import ssl
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import RowMapping, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.config.settings import Settings

Status = Literal["pending", "approved", "rejected"]
COLUMNS = (
    "id,symbol,reason,status,source,created_at,reviewed_at,reviewed_by,review_reason"
)
TABLE = "_suggestions.ticker_suggestions"
# Fixed identifiers only; every value is a bound parameter.
SELECT_ALL = f"SELECT {COLUMNS} FROM {TABLE} ORDER BY created_at DESC LIMIT :n"
SELECT_STATUS = (
    f"SELECT {COLUMNS} FROM {TABLE} WHERE status=:status "
    "ORDER BY created_at DESC LIMIT :n"
)
SELECT_SYMBOL = f"SELECT {COLUMNS} FROM {TABLE} WHERE symbol=:symbol"
INSERT_APPROVED = (
    f"INSERT INTO {TABLE}(symbol,reason,suggested_by,source,status,"
    "reviewed_at,reviewed_by,review_reason) VALUES (:symbol,:reason,:caller,"
    "'admin','approved',now(),:reviewer,:reason) "
    f"ON CONFLICT(symbol) DO NOTHING RETURNING {COLUMNS}"
)
UPDATE_REVIEW = (
    f"UPDATE {TABLE} SET status=:status,reviewed_at=now(),reviewed_by=:reviewer,"
    f"review_reason=:reason WHERE id=:id RETURNING {COLUMNS}"
)


@dataclass(frozen=True)
class Suggestion:
    id: UUID
    symbol: str
    reason: str
    status: str
    source: str
    created_at: datetime
    reviewed_at: datetime | None
    reviewed_by: str | None
    review_reason: str | None


class SuggestionNotFoundError(LookupError):
    pass


def create_engine(settings: Settings) -> AsyncEngine:
    url = make_url(settings.DATABASE_URL.get_secret_value())
    tls: ssl.SSLContext | bool = False
    if url.query.get("sslmode") == "verify-full":
        ca = url.query.get("sslrootcert")
        tls = ssl.create_default_context(cafile=str(ca) if ca else None)
    url = url.difference_update_query(["sslmode", "sslrootcert"])
    url = url.set(drivername="postgresql+asyncpg")
    return create_async_engine(
        url,
        pool_size=settings.DATABASE_POOL_SIZE,
        max_overflow=0,
        pool_timeout=settings.DATABASE_POOL_TIMEOUT,
        pool_pre_ping=True,
        pool_recycle=1800,
        hide_parameters=True,
        connect_args={
            "ssl": tls,
            "timeout": 10,
            "server_settings": {
                "application_name": "momentum-admin-api",
                "statement_timeout": "10000",
                "idle_in_transaction_session_timeout": "10000",
                # Free a dead client slot in ~90 s (Aiven default: ~4 min).
                "tcp_keepalives_idle": "60",
                "tcp_keepalives_interval": "10",
                "tcp_keepalives_count": "3",
                "client_connection_check_interval": "10000",
            },
        },
    )


def caller_fingerprint(reviewer: str) -> str:
    """suggested_by holds a 64-hex fingerprint, never the operator's identity."""
    return hashlib.sha256(f"admin:{reviewer}".encode()).hexdigest()


def _suggestion(row: RowMapping) -> Suggestion:
    return Suggestion(**{name: row[name] for name in COLUMNS.split(",")})


class SuggestionRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def ping(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def list(self, status: Status | None, limit: int) -> list[Suggestion]:
        query = SELECT_ALL if status is None else SELECT_STATUS
        async with self.engine.connect() as connection:
            rows = await connection.execute(text(query), {"status": status, "n": limit})
            return [_suggestion(row) for row in rows.mappings()]

    async def add_approved(
        self, symbol: str, reason: str, reviewer: str
    ) -> tuple[Suggestion, bool]:
        """Insert an approved admin ticker, or approve the existing suggestion."""
        async with self.engine.begin() as connection:
            row = (
                (
                    await connection.execute(
                        text(INSERT_APPROVED),
                        {
                            "symbol": symbol,
                            "reason": reason,
                            "caller": caller_fingerprint(reviewer),
                            "reviewer": reviewer,
                        },
                    )
                )
                .mappings()
                .first()
            )
            if row is not None:
                return _suggestion(row), True
            existing = await self._by_symbol(connection, symbol)
            if existing.status == "approved":
                return existing, False
            return await self._review(
                connection, existing.id, "approved", reason, reviewer
            ), False

    async def review(
        self, suggestion_id: UUID, status: Status, reason: str, reviewer: str
    ) -> Suggestion:
        async with self.engine.begin() as connection:
            return await self._review(
                connection, suggestion_id, status, reason, reviewer
            )

    @staticmethod
    async def _review(
        connection: AsyncConnection,
        suggestion_id: UUID,
        status: Status,
        reason: str,
        reviewer: str,
    ) -> Suggestion:
        row = (
            (
                await connection.execute(
                    text(UPDATE_REVIEW),
                    {
                        "id": suggestion_id,
                        "status": status,
                        "reason": reason,
                        "reviewer": reviewer,
                    },
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise SuggestionNotFoundError
        return _suggestion(row)

    @staticmethod
    async def _by_symbol(connection: AsyncConnection, symbol: str) -> Suggestion:
        row = (
            (
                await connection.execute(
                    text(SELECT_SYMBOL),
                    {"symbol": symbol},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise SuggestionNotFoundError
        return _suggestion(row)
