import { Component, computed, inject, OnDestroy, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ApiService } from './api.service';
import type { Account, AlertChannels, AlertDelivery, AlertEvent, BacktestResult, Dataset, Job, OptimizationResult, PortfolioSnapshot, Readiness } from './models';
import { equityPolyline, parsePeriods } from './research-utils';

type Tab = 'Overview' | 'Accounts' | 'Positions' | 'Backtesting' | 'Optimization' | 'Alerts';

@Component({ selector: 'app-root', standalone: true, imports: [CommonModule, FormsModule], templateUrl: './app.component.html' })
export class AppComponent implements OnInit, OnDestroy {
  readonly api = inject(ApiService);
  readonly tabs: Tab[] = ['Overview', 'Accounts', 'Positions', 'Backtesting', 'Optimization', 'Alerts'];
  readonly tab = signal<Tab>('Overview');
  readonly accounts = signal<Account[]>([]);
  readonly datasets = signal<Dataset[]>([]);
  readonly jobs = signal<Job[]>([]);
  readonly alerts = signal<AlertEvent[]>([]);
  readonly portfolios = signal<PortfolioSnapshot[]>([]);
  readonly channels = signal<AlertChannels | null>(null);
  readonly deliveries = signal<AlertDelivery[]>([]);
  readonly accountFilter = signal('');
  readonly filteredPortfolios = computed(() => this.portfolios().filter(item => !this.accountFilter() || item.accountId === this.accountFilter()));
  readonly portfolioTotal = computed(() => {
    const snapshots = this.filteredPortfolios();
    return snapshots.length && snapshots.every(item => !item.stale && item.positionPnl !== null)
      ? snapshots.reduce((total, item) => total + (item.positionPnl ?? 0), 0) : null;
  });
  readonly readiness = signal<Readiness | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly streamState = signal('Disconnected');
  readonly selectedJob = signal<Job | null>(null);
  readonly comparisons = signal<{job: Job; result: BacktestResult}[]>([]);
  readonly report = computed<BacktestResult | null>(() => {
    const job = this.selectedJob();
    if (!job?.resultJson) return null;
    const result: unknown = JSON.parse(job.resultJson);
    return job.kind !== 'BACKTEST' ? (result as OptimizationResult).holdout : result as BacktestResult;
  });
  readonly study = computed<OptimizationResult | null>(() => {
    const job = this.selectedJob();
    return job && job.kind !== 'BACKTEST' && job.resultJson ? JSON.parse(job.resultJson) as OptimizationResult : null;
  });
  readonly chart = computed(() => equityPolyline(this.report()?.equity ?? []));
  readonly completed = computed(() => this.jobs().filter(job => job.status === 'COMPLETED').length);
  username = 'owner'; password = '';
  accountName = ''; broker: Account['broker'] = 'ZERODHA'; clientId = '';
  credentialAccount = ''; apiKey = ''; apiSecret = ''; accessToken = ''; tokenExpiry = '';
  datasetId = ''; strategy = 'EMA_CROSSOVER'; fast = 9; slow = 21; openingRange = 15;
  capital = 100000; quantity = 1; lotSize = 1; stop = 1; target = 2; slippage = 5; charge = 10; fixedCharge = 0;
  historyAccount = ''; historyLabel = ''; instrumentId = ''; segment = 'NSE'; interval = 5;
  from = ''; to = ''; verified = false; unadjusted = false;
  fastPeriods = '5,9,12'; slowPeriods = '21,30'; search = 'GRID'; trials = 10; seed = 42;
  trainEnd = 500; validationEnd = 800; embargo = 30; minimumTrades = 3; maxSeconds = 60;
  walkForward = false; foldCount = 3; testBars = 100;
  private stream?: EventSource;
  private refreshTimer?: ReturnType<typeof setTimeout>;
  private lastRevision = '';
  private notified = new Set<string>();
  private notificationsInitialized = false;

  async ngOnInit(): Promise<void> {
    await this.perform(async () => { await this.api.refreshSession(); if (this.api.session()?.authenticated) await this.connected(); });
  }
  ngOnDestroy(): void { this.stream?.close(); clearTimeout(this.refreshTimer); }
  async perform(action: () => Promise<void>): Promise<void> {
    this.error.set(''); this.busy.set(true);
    try { await action(); } catch (error) { this.error.set(error instanceof Error ? error.message : 'Unexpected request failure'); }
    finally { this.busy.set(false); }
  }
  async signIn(): Promise<void> {
    const password = this.password; this.password = '';
    await this.perform(async () => { await this.api.login(this.username, password); await this.connected(); });
  }
  async signOut(): Promise<void> {
    this.stream?.close(); clearTimeout(this.refreshTimer);
    await this.perform(() => this.api.logout());
    this.accounts.set([]); this.jobs.set([]); this.datasets.set([]); this.alerts.set([]); this.selectedJob.set(null);
    this.portfolios.set([]); this.channels.set(null); this.deliveries.set([]); this.notified.clear();
    this.notificationsInitialized = false;
    this.comparisons.set([]); this.apiSecret = ''; this.accessToken = ''; this.password = '';
  }
  async refresh(): Promise<void> {
    const [accounts, datasets, jobs, alerts, readiness, portfolios, channels, deliveries] = await Promise.all([
      this.api.request<Account[]>('/accounts'), this.api.request<Dataset[]>('/datasets'),
      this.api.request<Job[]>('/research'), this.api.request<AlertEvent[]>('/alerts'),
      this.api.request<Readiness>('/execution/readiness'), this.api.request<PortfolioSnapshot[]>('/portfolio'),
      this.api.request<AlertChannels>('/alerts/channels'), this.api.request<AlertDelivery[]>('/alerts/deliveries')
    ]);
    this.accounts.set(accounts); this.datasets.set(datasets); this.jobs.set(jobs); this.alerts.set(alerts); this.readiness.set(readiness);
    this.portfolios.set(portfolios); this.channels.set(channels); this.deliveries.set(deliveries);
    const selected = this.selectedJob();
    if (selected) {
      const updated = jobs.find(job => job.id === selected.id);
      if (updated && (updated.status !== selected.status || !selected.resultJson)) {
        this.selectedJob.set(updated.status === 'COMPLETED' ? await this.api.request<Job>(`/research/${updated.id}`) : updated);
      }
    }
    if (this.notificationsInitialized) {
      for (const alert of alerts.filter(item => !this.notified.has(item.id))) {
        if ('Notification' in window && Notification.permission === 'granted') {
          new Notification(alert.title, { body: alert.detail });
        }
      }
    }
    alerts.forEach(alert => this.notified.add(alert.id));
    this.notificationsInitialized = true;
  }
  private async connected(): Promise<void> {
    await this.refresh(); this.stream?.close();
    this.stream = new EventSource('/api/dashboard/events');
    this.stream.addEventListener('revision', event => {
      this.streamState.set('Connected');
      const revision = (event as MessageEvent<string>).data;
      if (revision !== this.lastRevision) {
        this.lastRevision = revision; clearTimeout(this.refreshTimer);
        this.refreshTimer = setTimeout(() => { void this.refresh().catch(error => this.error.set(String(error))); }, 250);
      }
    });
    this.stream.onerror = () => this.streamState.set('Reconnecting');
  }
  async addAccount(): Promise<void> {
    await this.perform(async () => {
      await this.api.request('/accounts', { name: this.accountName, broker: this.broker, clientId: this.clientId });
      this.accountName = ''; this.clientId = ''; await this.refresh();
    });
  }
  async saveKeys(): Promise<void> {
    const apiSecret = this.apiSecret; this.apiSecret = '';
    await this.perform(async () => { await this.api.request(`/accounts/${this.credentialAccount}/keys`, {apiKey: this.apiKey, apiSecret}); });
  }
  async connectZerodha(): Promise<void> {
    await this.perform(async () => {
      const response = await this.api.request<{url: string}>(`/accounts/${this.credentialAccount}/zerodha-login`, {});
      const url = new URL(response.url);
      if (url.origin !== 'https://kite.zerodha.com') throw new Error('Unexpected broker login destination');
      window.location.assign(url.toString());
    });
  }
  async connectDhan(): Promise<void> {
    const accessToken = this.accessToken; this.accessToken = '';
    await this.perform(async () => {
      await this.api.request(`/accounts/${this.credentialAccount}/dhan-token`, {accessToken, expiresAt: new Date(this.tokenExpiry).toISOString()});
      await this.refresh();
    });
  }
  async download(): Promise<void> {
    await this.perform(async () => {
      const dataset = await this.api.request<Dataset>('/datasets/download', {
        accountId: this.historyAccount, label: this.historyLabel, instrumentId: this.instrumentId,
        segment: this.segment, instrumentType: 'EQUITY', intervalMinutes: Number(this.interval), from: this.from, to: this.to,
        lotSize: Number(this.lotSize), metadataVerified: this.verified, acceptUnadjustedPrices: this.unadjusted
      });
      this.datasetId = dataset.id; await this.refresh();
    });
  }
  private config(): object {
    return {
      strategy: {kind: this.strategy, fastPeriod: Number(this.fast), slowPeriod: Number(this.slow), openingRangeMinutes: Number(this.openingRange)},
      initialCapital: Number(this.capital), quantity: Number(this.quantity), lotSize: Number(this.lotSize),
      stopFraction: Number(this.stop)/100, targetFraction: Number(this.target)/100,
      slippageBps: Number(this.slippage), chargeBps: Number(this.charge), fixedChargePerOrder: Number(this.fixedCharge)
    };
  }
  async run(optimize = false): Promise<void> {
    await this.perform(async () => {
      const selection = optimize ? {
        base: this.config(), fastPeriods: parsePeriods(this.fastPeriods), slowPeriods: parsePeriods(this.slowPeriods), search: this.search,
        maxTrials: Number(this.trials), seed: Number(this.seed), trainEndIndex: Number(this.trainEnd), validationEndIndex: Number(this.validationEnd),
        embargoBars: Number(this.embargo), minimumTrades: Number(this.minimumTrades), maxSeconds: Number(this.maxSeconds)
      } : null;
      const study = this.walkForward ? { selection, testBars: Number(this.testBars), foldCount: Number(this.foldCount) } : selection;
      const body = optimize ? {datasetId: this.datasetId, study} : {datasetId: this.datasetId, config: this.config()};
      const endpoint = optimize ? this.walkForward ? 'walkforwards' : 'optimizations' : 'backtests';
      const job = await this.api.request<Job>(`/research/${endpoint}`, body);
      this.selectedJob.set(job); await this.refresh();
    });
  }
  async cancel(job: Job): Promise<void> {
    await this.perform(async () => { await this.api.request(`/research/${job.id}/cancel`, {}); await this.refresh(); });
  }
  async monitorAccount(snapshot: PortfolioSnapshot): Promise<void> {
    await this.perform(async () => {
      await this.api.request(`/portfolio/${snapshot.accountId}/monitoring`, {enabled: !snapshot.monitoringEnabled});
      await this.refresh();
    });
  }
  async refreshPortfolio(snapshot: PortfolioSnapshot): Promise<void> {
    await this.perform(async () => { await this.api.request(`/portfolio/${snapshot.accountId}/refresh`, {}); });
  }
  async enableNotifications(): Promise<void> {
    if ('Notification' in window) await Notification.requestPermission();
    else this.error.set('This browser does not support desktop notifications.');
  }
  async showJob(job: Job): Promise<void> {
    this.tab.set(job.kind !== 'BACKTEST' ? 'Optimization' : 'Backtesting');
    await this.perform(async () => { this.selectedJob.set(await this.api.request<Job>(`/research/${job.id}`)); });
  }
  isCompared(id: string): boolean { return this.comparisons().some(item => item.job.id === id); }
  async compare(job: Job): Promise<void> {
    if (this.isCompared(job.id)) {
      this.comparisons.update(items => items.filter(item => item.job.id !== job.id));
      return;
    }
    await this.perform(async () => {
      if (this.comparisons().length >= 4) throw new Error('Compare at most four completed backtests at a time.');
      const full = await this.api.request<Job>(`/research/${job.id}`);
      if (full.kind !== 'BACKTEST' || full.status !== 'COMPLETED' || !full.resultJson) throw new Error('Only completed individual backtests can be compared.');
      this.comparisons.update(items => [...items, {job: full, result: JSON.parse(full.resultJson!) as BacktestResult}]);
    });
  }
}
