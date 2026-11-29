"""Real PostgreSQL: the migrated schema, the admin role's grants and the SQL.

Runs against the momentum-api disposable fixture (scripts/test_database.sh in
momentum-api), which applies bootstrap.sql and the full Liquibase chain.
"""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config.settings import Settings
from app.repository import SuggestionRepository, create_engine

pytestmark = pytest.mark.skipif(
    os.getenv("MOMENTUM_ADMIN_TEST_DATABASE") != "1",
    reason="Set MOMENTUM_ADMIN_TEST_DATABASE=1 with the disposable fixture running",
)
URL = "postgresql://momentum_suggestions_admin:local-only@127.0.0.1:55473/momentum"


@pytest.fixture
async def repo():
    settings = Settings(_env_file=None, DATABASE_URL=URL, API_TOKEN="x" * 24)
    engine = create_engine(settings)
    yield SuggestionRepository(engine)
    await engine.dispose()


async def should_add_review_and_list_through_the_real_grants(repo):
    symbol = "ZZADM" + os.urandom(3).hex().upper()
    added, created = await repo.add_approved(symbol, "integration", "ops@example.com")
    assert created and added.status == "approved" and added.source == "admin"
    again, created = await repo.add_approved(symbol, "integration", "ops@example.com")
    assert not created and again.id == added.id
    rejected = await repo.review(added.id, "rejected", "test", "ops@example.com")
    assert rejected.status == "rejected" and rejected.review_reason == "test"
    listed = await repo.list("rejected", 500)
    assert added.id in {item.id for item in listed}
    approved, _ = await repo.add_approved(symbol, "back", "ops@example.com")
    assert approved.status == "approved"


async def should_not_reach_analysis_data_or_delete(repo):
    for statement in (
        "SELECT 1 FROM _analysis.analysis_results LIMIT 1",
        "DELETE FROM _suggestions.ticker_suggestions",
        "UPDATE _suggestions.ticker_suggestions SET symbol=symbol",
    ):
        async with repo.engine.connect() as connection:
            with pytest.raises(DBAPIError, match="permission denied"):
                await connection.execute(text(statement))


async def should_report_unknown_suggestions(repo):
    from uuid import uuid4

    from app.repository import SuggestionNotFoundError

    await repo.ping()
    with pytest.raises(SuggestionNotFoundError):
        await repo.review(uuid4(), "approved", "", "ops@example.com")
