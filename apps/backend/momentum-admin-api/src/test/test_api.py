"""HTTP contract of the admin API against an in-memory repository."""

import base64
import json
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.config.settings import Settings
from app.main import create_app
from app.repository import Status, Suggestion, SuggestionNotFoundError

TOKEN = "local-admin-token-123456"
URL = "postgresql://momentum_suggestions_admin:secret@localhost/momentum"


class FakeRepository:
    def __init__(self) -> None:
        self.items: dict[UUID, Suggestion] = {}

    def seed(self, symbol: str, status: str = "pending") -> Suggestion:
        item = Suggestion(
            uuid4(),
            symbol,
            "from mcp",
            status,
            "mcp",
            datetime.now(UTC),
            None,
            None,
            None,
        )
        self.items[item.id] = item
        return item

    async def ping(self) -> None:
        return None

    async def list(self, status: Status | None, limit: int) -> list[Suggestion]:
        values = [i for i in self.items.values() if status in (None, i.status)]
        return values[:limit]

    async def add_approved(self, symbol, reason, reviewer):
        for item in self.items.values():
            if item.symbol == symbol:
                if item.status == "approved":
                    return item, False
                return await self.review(item.id, "approved", reason, reviewer), False
        item = Suggestion(
            uuid4(),
            symbol,
            reason,
            "approved",
            "admin",
            datetime.now(UTC),
            datetime.now(UTC),
            reviewer,
            reason,
        )
        self.items[item.id] = item
        return item, True

    async def review(self, suggestion_id, status, reason, reviewer):
        if suggestion_id not in self.items:
            raise SuggestionNotFoundError
        item = replace(
            self.items[suggestion_id],
            status=status,
            reviewed_at=datetime.now(UTC),
            reviewed_by=reviewer,
            review_reason=reason,
        )
        self.items[suggestion_id] = item
        return item


def settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        **({"DATABASE_URL": URL, "API_TOKEN": TOKEN} | overrides),
    )


@pytest.fixture
def repo() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
async def client(repo):
    app = create_app(settings(), repo)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://admin",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as http,
    ):
        yield http


async def should_require_the_operator_token(client):
    assert (
        await client.get("/v1/suggestions", headers={"Authorization": ""})
    ).status_code == 401
    wrong = {"Authorization": "Bearer not-the-token-at-all"}
    assert (await client.get("/v1/suggestions", headers=wrong)).status_code == 401
    assert (
        await client.get("/health", headers={"Authorization": ""})
    ).status_code == 200


async def should_list_pending_suggestions_by_default(client, repo):
    pending = repo.seed("NVDA")
    repo.seed("TSLA", "rejected")
    response = await client.get("/v1/suggestions")
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [str(pending.id)]
    every = await client.get("/v1/suggestions", params={"status": "all"})
    assert len(every.json()) == 2


async def should_add_a_ticker_as_approved_and_be_idempotent(client):
    first = await client.post(
        "/v1/tickers", json={"symbol": " aapl ", "reason": "NDX top 10"}
    )
    assert first.status_code == 201
    body = first.json()
    assert (body["symbol"], body["status"], body["source"]) == (
        "AAPL",
        "approved",
        "admin",
    )
    assert body["reviewed_by"] == "local-operator"
    again = await client.post("/v1/tickers", json={"symbol": "AAPL"})
    assert again.status_code == 200
    assert again.json()["id"] == body["id"]


async def should_approve_a_pending_suggestion_when_its_ticker_is_added(client, repo):
    pending = repo.seed("MSFT")
    response = await client.post("/v1/tickers", json={"symbol": "MSFT"})
    assert response.status_code == 200
    assert response.json()["id"] == str(pending.id)
    assert response.json()["status"] == "approved"


@pytest.mark.parametrize("symbol", ["", "aapl;drop", "A" * 33, "-AAPL"])
async def should_reject_invalid_symbols(client, symbol):
    response = await client.post("/v1/tickers", json={"symbol": symbol})
    assert response.status_code == 422


async def should_approve_and_reject_suggestions(client, repo):
    item = repo.seed("AMZN")
    approved = await client.post(f"/v1/suggestions/{item.id}/approve", json={})
    assert approved.json()["status"] == "approved"
    no_reason = await client.post(f"/v1/suggestions/{item.id}/reject", json={})
    assert no_reason.status_code == 422
    rejected = await client.post(
        f"/v1/suggestions/{item.id}/reject", json={"reason": "Not liquid"}
    )
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["review_reason"] == "Not liquid"


async def should_return_404_for_unknown_suggestions(client):
    response = await client.post(f"/v1/suggestions/{uuid4()}/approve", json={})
    assert response.status_code == 404


def jwt(claims: dict) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    return f"e30.{payload.decode()}.SIGNATURE_REMOVED_BY_GOOGLE"


@pytest.fixture
async def cloud_run(monkeypatch, repo):
    monkeypatch.setenv("K_SERVICE", "momentum-admin-api")
    app = create_app(settings(AUTH_MODE="cloud_run", API_TOKEN=""), repo)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://admin") as http,
    ):
        yield http


def bearer(**claims: str) -> str:
    return f"Bearer {jwt(claims)}"


async def should_record_the_cloud_run_caller_email(cloud_run):
    headers = {"Authorization": bearer(email="ops@example.com")}
    ok = await cloud_run.post("/v1/tickers", json={"symbol": "GOOGL"}, headers=headers)
    assert ok.json()["reviewed_by"] == "ops@example.com"
    for credential, status in ((bearer(), 403), ("Bearer a.b!.c", 403)):
        response = await cloud_run.get(
            "/v1/suggestions", headers={"Authorization": credential}
        )
        assert response.status_code == status


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://momentum_results_reader:secret@localhost/momentum",
        "postgresql://momentum_suggestions_admin:secret@localhost/other",
        "postgresql://momentum_suggestions_admin:secret@db.example/momentum",
        "postgresql://momentum_suggestions_admin@localhost/momentum",
        "mysql://momentum_suggestions_admin:secret@localhost/momentum",
    ],
)
def should_reject_other_roles_and_unsafe_urls(url):
    with pytest.raises(ValidationError):
        settings(DATABASE_URL=url)


def should_hide_secrets_in_validation_errors():
    with pytest.raises(ValidationError) as raised:
        settings(DATABASE_URL="postgresql://x:PRIVATE-PASS@localhost/momentum")
    assert "PRIVATE-PASS" not in str(raised.value)


def should_require_a_long_token_and_a_cloud_run_service(monkeypatch):
    with pytest.raises(ValidationError):
        settings(API_TOKEN="short")
    monkeypatch.delenv("K_SERVICE", raising=False)
    with pytest.raises(ValidationError):
        settings(AUTH_MODE="cloud_run", API_TOKEN="")


async def should_report_readiness(client):
    assert (await client.get("/ready")).json() == {"status": "ready"}


async def should_hide_storage_failures(client, repo, monkeypatch):
    from sqlalchemy.exc import OperationalError

    async def broken(*_args):
        raise OperationalError("SELECT PRIVATE", {"pw": "PRIVATE"}, Exception())

    monkeypatch.setattr(repo, "list", broken)
    response = await client.get("/v1/suggestions")
    assert response.status_code == 503
    assert "PRIVATE" not in response.text


@pytest.mark.parametrize(
    "url",
    [
        "not a url",
        "postgresql://momentum_suggestions_admin:s@localhost/momentum?sslmode=require",
        "postgresql://momentum_suggestions_admin:s@localhost/momentum?options=x",
    ],
)
def should_reject_malformed_database_options(url):
    with pytest.raises(ValidationError):
        settings(DATABASE_URL=url)


async def should_ignore_an_authorization_header_cloud_run_did_not_verify(cloud_run):
    # With both headers, Cloud Run verifies only X-Serverless-Authorization.
    headers = {
        "X-Serverless-Authorization": bearer(email="me@x.io"),
        "Authorization": bearer(email="victim@x.io"),
    }
    response = await cloud_run.post(
        "/v1/tickers", json={"symbol": "META"}, headers=headers
    )
    assert response.json()["reviewed_by"] == "me@x.io"
