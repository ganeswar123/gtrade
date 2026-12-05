import type { Session } from './models';

export class SessionClient {
  private current: Session | null = null;
  private readonly transport: typeof fetch;
  private readonly onSession: (session: Session | null) => void;

  constructor(onSession: (session: Session | null) => void, transport: typeof fetch = fetch) {
    this.onSession = onSession;
    this.transport = transport;
  }

  private setSession(session: Session | null): void {
    this.current = session;
    this.onSession(session);
  }

  async request<T>(path: string, body?: unknown): Promise<T> {
    const response = await this.transport(`/api${path}`, {
      method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin',
      headers: body === undefined ? {} : { 'Content-Type': 'application/json', 'X-XSRF-TOKEN': this.current?.csrfToken ?? '' },
      body: body === undefined ? undefined : JSON.stringify(body)
    });
    if (!response.ok) {
      if (response.status === 401) this.setSession(null);
      const error: unknown = await response.json().catch(() => null);
      const detail = error && typeof error === 'object' && 'detail' in error ? String(error.detail) : `Request failed (${response.status})`;
      throw new Error(detail);
    }
    if (response.status === 204 || response.headers.get('content-length') === '0') return undefined as T;
    const text = await response.text();
    return text ? JSON.parse(text) as T : undefined as T;
  }

  async refreshSession(): Promise<void> {
    this.setSession(await this.request<Session>('/session'));
  }

  async login(username: string, password: string): Promise<void> {
    await this.refreshSession();
    const response = await this.transport('/api/login', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-XSRF-TOKEN': this.current?.csrfToken ?? '' },
      body: new URLSearchParams({ username, password })
    });
    if (response.status !== 204) throw new Error('Sign-in failed. Check your credentials.');
    await this.refreshSession();
    if (!this.current?.authenticated) throw new Error('The server did not establish an authenticated session.');
  }

  async logout(): Promise<void> {
    await this.request<void>('/logout', {});
    this.setSession(null);
    await this.refreshSession();
  }
}
