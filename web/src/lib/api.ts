import type { Action, ActionResponse, Conversation, Filter, Job, Queue, Session, Submission } from "./types";

const prefix = "/api/workspace";

export class DemoError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

async function request<T>(path: string, method = "GET", data?: unknown, headers?: Record<string, string>): Promise<T> {
  const response = await fetch(prefix + path, {
    method, cache: "no-store", headers: {
      ...headers, ...(data === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!response.ok) {
    const info = await response.json().catch(() => ({}));
    throw new DemoError(response.status, info.code ?? "RETRY_LATER", info.message ?? "The demo desk is unavailable.");
  }
  return response.json();
}

let starting: Promise<Session> | null = null;

export type IdempotentAttempt = { body: string; key: string };

export function requestKey(value: object, ref: { current: IdempotentAttempt | null }): string {
  const body = JSON.stringify(value);
  if (!ref.current || ref.current.body !== body) ref.current = { body, key: crypto.randomUUID() };
  return ref.current.key;
}

export const api = {
  start: () => {
    starting ??= request<Session>("/session", "POST", { version: "demo-v1" })
      .finally(() => { starting = null; });
    return starting;
  },
  queue: (filter: Filter = "all", query = "") =>
    request<Queue>(`/conversations?${new URLSearchParams({ filter, q: query, limit: "40" })}`),
  detail: (id: string) => request<Conversation>(`/conversations/${id}`),
  action: (id: string, revision: number, action: Action) =>
    request<ActionResponse>(`/conversations/${id}/actions`, "PATCH", action, { "If-Match": String(revision) }),
  submit: (data: Submission, idempotencyKey: string) =>
    request<Job>("/conversations", "POST", data, { "Idempotency-Key": idempotencyKey }),
  job: (id: string) => request<Job>(`/jobs/${id}`),
  reset: (revision: number, idempotencyKey: string) =>
    request<Session>("/session/reset", "POST", { revision }, { "Idempotency-Key": idempotencyKey }),
  exportUrl: (id: string) => `${prefix}/conversations/${id}/handoff.txt`,
};
