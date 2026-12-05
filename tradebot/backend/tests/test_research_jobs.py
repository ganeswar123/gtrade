"""Durable research completion and engine-version boundaries survive process races."""

from sqlalchemy import update

from conftest import configuration, create_owner_account, seed_dataset, sign_in
from tradebot.database import job
from tradebot.serialization import dumps, loads


def test_late_cancellation_discards_completed_result(client, engine):
    http, services = client
    owner = create_owner_account(http, sign_in(http))
    source = seed_dataset(services, owner["id"])
    queued = services.research.submit("BACKTEST", source["id"], configuration())
    with engine.begin() as connection:
        connection.execute(update(job).where(job.c.id == queued["id"]).values(
            status="RUNNING", cancel_requested=True,
        ))
    services.research._finish(queued["id"], "COMPLETED", dumps({"netPnl": 100}), None)
    saved = services.research.find(queued["id"])
    assert saved["status"] == "CANCELLED" and saved["resultJson"] is None


def test_java_queued_runs_are_not_silently_replayed_by_the_python_engine(client, engine):
    http, services = client
    owner = create_owner_account(http, sign_in(http))
    source = seed_dataset(services, owner["id"])
    queued = services.research.submit("BACKTEST", source["id"], configuration())
    manifest = loads(queued["requestJson"])
    manifest["engineVersion"] = "bar-engine-1"
    with engine.begin() as connection:
        connection.execute(update(job).where(job.c.id == queued["id"]).values(
            request_json=dumps(manifest),
        ))
    assert services.research.run_once()
    saved = services.research.find(queued["id"])
    assert saved["status"] == "FAILED" and saved["resultJson"] is None
    assert "engine version is unavailable" in saved["errorMessage"]
