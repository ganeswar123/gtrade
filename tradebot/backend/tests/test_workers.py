"""Worker CLI roles are isolated, close resources and fail clearly in one-shot mode."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tradebot import worker


@pytest.fixture
def worker_services(settings, monkeypatch):
    services = SimpleNamespace(
        research=SimpleNamespace(run_once=Mock(return_value=False)),
        portfolio=SimpleNamespace(poll=Mock()),
        alerts=SimpleNamespace(run_once=Mock(return_value=False)),
        execution=SimpleNamespace(run_once=Mock(return_value=False),
                                  reconcile_due_accounts=Mock()),
        sessions=SimpleNamespace(cleanup=Mock()), close=Mock(),
    )
    monkeypatch.setattr(worker.Settings, "from_env", lambda: settings)
    monkeypatch.setattr(worker, "build_services", lambda configuration: services)
    monkeypatch.setattr(worker.signal, "signal", lambda *args: None)
    monkeypatch.setattr(worker.time, "monotonic", lambda: 1000.0)
    return services


@pytest.mark.parametrize("role", ["research", "monitor", "alerts", "execution"])
def test_one_shot_worker_executes_only_selected_role(role, worker_services, monkeypatch):
    monkeypatch.setattr("sys.argv", ["tradebot-worker", role, "--once"])
    worker.main()
    services = worker_services
    assert services.research.run_once.call_count == (role == "research")
    assert services.portfolio.poll.call_count == (role == "monitor")
    assert services.alerts.run_once.call_count == (role == "alerts")
    assert services.execution.run_once.call_count == (role == "execution")
    assert services.execution.reconcile_due_accounts.call_count == (role == "execution")
    services.close.assert_called_once()


def test_one_shot_worker_exits_unsuccessfully_on_failure(worker_services, monkeypatch):
    monkeypatch.setattr("sys.argv", ["tradebot-worker", "research", "--once"])
    worker_services.research.run_once.side_effect = RuntimeError("test fixture failure")
    with pytest.raises(SystemExit) as failure:
        worker.main()
    assert failure.value.code == 1
    worker_services.close.assert_called_once()
