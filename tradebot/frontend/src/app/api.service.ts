import { Injectable, signal } from '@angular/core';
import type { Session } from './models';
import { SessionClient } from './session-client';

@Injectable({ providedIn: 'root' })
export class ApiService {
  readonly session = signal<Session | null>(null);
  private readonly client = new SessionClient(session => this.session.set(session));

  request<T>(path: string, body?: unknown): Promise<T> { return this.client.request<T>(path, body); }
  refreshSession(): Promise<void> { return this.client.refreshSession(); }
  login(username: string, password: string): Promise<void> { return this.client.login(username, password); }
  logout(): Promise<void> { return this.client.logout(); }
}
