export interface Session { authenticated: boolean; username: string; csrfToken: string; }
export interface Account { id: string; name: string; broker: 'ZERODHA' | 'DHAN'; clientId: string; tokenExpiresAt: string | null; authenticated: boolean; tradingMode: string; }
export interface Dataset { id: string; label: string; instrumentId: string; segment: string; intervalMinutes: number; startAt: string; endAt: string; checksum: string; barCount: number; metadata: string; }
export interface Job { id: string; kind: string; status: string; datasetId: string; requestJson: string; resultJson: string | null; errorMessage: string | null; cancelRequested: boolean; createdAt: string; }
export interface Trade { entryTime: string; exitTime: string; entryPrice: number; exitPrice: number; quantity: number; charges: number; netPnl: number; reason: string; }
export interface EquityPoint { time: string; value: number; }
export interface BacktestResult { engineVersion: string; netPnl: number; endingEquity: number; maxDrawdown: number; tradeCount: number; winRate: number | null; profitFactor: number | null; trades: Trade[]; equity: EquityPoint[]; assumptions: string[]; }
export interface Candidate { fast: number; slow: number; trainingPnl: number; validationPnl: number; validationTrades: number; eligible: boolean; }
export interface OptimizationResult { objective: string; candidates: Candidate[]; selected: Candidate | null; holdout: BacktestResult | null; warning: string; folds?: { number: number; testStart: string; testEnd: string; study: OptimizationResult }[]; }
export interface AlertEvent { id: string; severity: string; title: string; detail: string; createdAt: string; }
export interface Readiness { enabled: boolean; mode: string; reason: string; }
export interface PortfolioPosition { instrumentId: string; symbol: string; segment: string; product: string; quantity: number; realized: number; unrealized: number; brokerPnl: number; strategy: string; }
export interface PortfolioSnapshot { accountId: string; accountName: string; broker: string; fetchedAt: string | null; checkedAt: string | null; positions: PortfolioPosition[]; positionPnl: number | null; error: string | null; stale: boolean; monitoringEnabled: boolean; }
export interface AlertChannels { dashboard: boolean; telegram: boolean; email: boolean; semantics: string; }
export interface AlertDelivery { id: string; alertId: string; channel: string; status: string; attempts: number; nextAttemptAt: string; lastError: string | null; }
