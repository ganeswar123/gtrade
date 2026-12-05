"""Explicit dependency assembly reused by the API and isolated worker processes."""

from dataclasses import dataclass

from sqlalchemy.engine import Engine

from tradebot.accounts import AccountService
from tradebot.alerts import AlertDispatcher
from tradebot.brokers import BrokerGateway
from tradebot.config import Settings
from tradebot.database import open_engine
from tradebot.execution import ExecutionService
from tradebot.history import DatasetRepository, HistoryDownloader
from tradebot.portfolio import PortfolioMonitor
from tradebot.research import ResearchService
from tradebot.security import CredentialCipher, SessionService


@dataclass(repr=False)
class Services:
    """Application-scoped services; no credentials are displayed through repr."""

    settings: Settings
    engine: Engine
    gateway: BrokerGateway
    sessions: SessionService
    accounts: AccountService
    datasets: DatasetRepository
    history: HistoryDownloader
    research: ResearchService
    portfolio: PortfolioMonitor
    alerts: AlertDispatcher
    execution: ExecutionService

    def close(self) -> None:
        """Release HTTP connections and the database pool."""
        self.gateway.close()
        self.engine.dispose()


def build_services(settings: Settings, engine: Engine | None = None,
                   gateway: BrokerGateway | None = None) -> Services:
    """Construct injectable services without starting schedulers or making provider calls."""
    engine = engine or open_engine(settings)
    gateway = gateway or BrokerGateway()
    accounts = AccountService(engine, CredentialCipher(settings), gateway)
    datasets = DatasetRepository(engine)
    return Services(
        settings, engine, gateway, SessionService(engine, settings), accounts, datasets,
        HistoryDownloader(accounts, gateway), ResearchService(engine, settings, datasets),
        PortfolioMonitor(engine, settings, accounts, gateway),
        AlertDispatcher(engine, settings, gateway),
        ExecutionService(engine, settings, accounts, gateway),
    )
