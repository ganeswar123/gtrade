"""A durable PostgreSQL research queue executed outside the API process."""

import time
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Engine

from tradebot.alerts import publish
from tradebot.backtest import ENGINE_VERSION, run_backtest
from tradebot.config import Settings
from tradebot.database import job
from tradebot.errors import Cancelled, DomainError
from tradebot.history import DatasetRepository
from tradebot.optimization import optimize, walk_forward
from tradebot.schemas import BacktestConfig, OptimizationRequest, WalkForwardRequest
from tradebot.serialization import dumps, loads, utc_now


def job_view(row, summary: bool = False) -> dict:
    """Expose one job without leaking full result payloads into list responses."""
    return {"id": row["id"], "kind": row["kind"], "status": row["status"],
            "datasetId": row["dataset_id"], "requestJson": row["request_json"],
            "resultJson": None if summary else row["result_json"],
            "errorMessage": row["error_message"], "cancelRequested": row["cancel_requested"],
            "createdAt": row["created_at"]}


class ResearchService:
    """Persist bounded reproducible work without invoking any broker execution adapter."""

    def __init__(self, engine: Engine, settings: Settings, datasets: DatasetRepository) -> None:
        self.engine, self.settings, self.datasets = engine, settings, datasets

    def list(self) -> list[dict]:
        """Return at most 100 metadata summaries without selecting stored result histories."""
        columns = [column for column in job.c if column.name != "result_json"]
        with self.engine.connect() as connection:
            return [job_view(row, summary=True) for row in connection.execute(
                select(*columns).order_by(job.c.created_at.desc()).limit(100),
            ).mappings()]

    def find(self, identifier: str) -> dict:
        """Retrieve a complete saved report on explicit request only."""
        with self.engine.connect() as connection:
            row = connection.execute(select(job).where(job.c.id == identifier)).mappings().first()
        if row is None:
            raise DomainError("Unknown research job")
        return job_view(row)

    def submit(self, kind: str, identifier: str,
               configuration: BacktestConfig | OptimizationRequest | WalkForwardRequest) -> dict:
        """Validate dataset alignment before committing a bounded, immutable run manifest."""
        source = self.datasets.find(identifier)
        base = (configuration if kind == "BACKTEST" else configuration.base
                if kind == "OPTIMIZATION" else configuration.selection.base)
        if base.strategy.kind == "OPTIONS_SPREAD":
            raise DomainError("Options spread requires synchronized exact-contract leg history")
        if (base.strategy.kind == "OPENING_RANGE_BREAKOUT"
                and base.strategy.opening_range_minutes % source["intervalMinutes"]):
            raise DomainError("Opening range must be a multiple of the dataset interval")
        if loads(source["metadata"])["lotSize"] != base.lot_size:
            raise DomainError("Run lot size must match the dataset's historical metadata")
        identifier = str(uuid4())
        manifest = dumps({"dataset": source, "configuration": configuration,
                          "engineVersion": ENGINE_VERSION, "strategyVersion": "templates-py-1",
                          "calendar": "NSE/BSE cash session; holiday completeness unverified"})
        with self.engine.begin() as connection:
            if self.engine.dialect.name == "postgresql":
                connection.exec_driver_sql("select pg_advisory_xact_lock(73842519)")
            pending = connection.execute(select(func.count()).select_from(job).where(
                job.c.status.in_(["QUEUED", "RUNNING"]),
            )).scalar_one()
            if pending >= 9:
                raise DomainError("Research queue is full; retry after a job finishes", 409)
            connection.execute(insert(job).values(
                id=identifier, kind=kind, status="QUEUED", dataset_id=source["id"],
                request_json=manifest, cancel_requested=False,
                created_at=utc_now(), updated_at=utc_now(),
            ))
        return self.find(identifier)

    def cancel(self, identifier: str) -> None:
        """Persist cancellation independently of the worker process."""
        self.find(identifier)
        with self.engine.begin() as connection:
            connection.execute(update(job).where(job.c.id == identifier,
                job.c.status.in_(["QUEUED", "RUNNING"])).values(cancel_requested=True))

    def run_once(self, stopping=lambda: False) -> bool:
        """Claim and execute one job; expired worker leases become interrupted, not replayed."""
        with self.engine.begin() as connection:
            connection.execute(update(job).where(job.c.status == "RUNNING",
                job.c.updated_at < utc_now() - timedelta(minutes=10)).values(
                    status="INTERRUPTED",
                    error_message="Worker interrupted; submit a new reproducible run",
                    updated_at=utc_now()))
            row = connection.execute(select(job).where(job.c.status == "QUEUED").order_by(
                job.c.created_at,
            ).limit(1).with_for_update(skip_locked=True)).mappings().first()
            if row is None:
                return False
            item = dict(row)
            connection.execute(update(job).where(job.c.id == item["id"]).values(
                status="RUNNING", updated_at=utc_now(),
            ))
        deadline, next_check, requested = time.monotonic() + 300, 0.0, item["cancel_requested"]

        def cancelled() -> bool:
            nonlocal next_check, requested
            if time.monotonic() > next_check:
                requested = self.find(item["id"])["cancelRequested"]
                next_check = time.monotonic() + 0.1
            return requested or stopping() or time.monotonic() > deadline

        try:
            if cancelled():
                raise Cancelled()
            manifest = loads(item["request_json"])
            if manifest.get("engineVersion") != ENGINE_VERSION:
                raise DomainError(
                    "Saved engine version is unavailable; submit a new reproducible run",
                )
            configuration = manifest["configuration"]
            bars = self.datasets.bars(item["dataset_id"])
            if item["kind"] == "BACKTEST":
                result = run_backtest(bars, BacktestConfig.model_validate(configuration), cancelled)
            elif item["kind"] == "OPTIMIZATION":
                result = optimize(
                    bars, OptimizationRequest.model_validate(configuration), cancelled,
                )
            else:
                result = walk_forward(
                    bars, WalkForwardRequest.model_validate(configuration), cancelled,
                )
            if cancelled():
                raise Cancelled()
            self._finish(item["id"], "COMPLETED", dumps(result), None)
        except Cancelled:
            self._finish(item["id"], "CANCELLED", None, "Cancelled or time budget reached")
        except DomainError as error:
            self._finish(item["id"], "FAILED", None, str(error)[:500])
        except Exception:
            self._finish(
                item["id"], "FAILED", None, "Research failed; inspect sanitized diagnostics",
            )
        return True

    def _finish(self, identifier: str, status: str, result: str | None, error: str | None) -> None:
        with self.engine.begin() as connection:
            row = connection.execute(select(job).where(
                job.c.id == identifier,
            ).with_for_update()).mappings().one()
            if row["status"] != "RUNNING":
                return
            if status == "COMPLETED" and row["cancel_requested"]:
                status, result, error = "CANCELLED", None, "Cancellation requested"
            connection.execute(update(job).where(job.c.id == identifier).values(
                status=status, result_json=result, error_message=error, updated_at=utc_now(),
            ))
            detail = (": " + error if error
                      else " finished. Open its report to review assumptions.")
            publish(connection, self.settings, "WARN" if status == "FAILED" else "INFO",
                    "Research " + status.lower(), "Run " + identifier + detail)
