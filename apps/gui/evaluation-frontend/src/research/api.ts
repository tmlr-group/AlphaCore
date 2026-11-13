import type { Source } from './model';
import { credentials } from '../workspace/client';

export async function research<T>(operation: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/research/${operation}`, {
    method: body ? 'POST' : 'GET', signal,
    headers: { ...credentials(), ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Request failed (${response.status})`);
  return data;
}

// Retain the request identity across a timeout, refresh, and repeated clicks.
// The server rejects the same identity with different submitted content.
export async function requestBody(operation: string, values: object) {
  const encoded = new TextEncoder().encode(JSON.stringify([sessionStorage.getItem('diana.auth.workspace') ?? 'local', operation, values]));
  const hash = await crypto.subtle.digest('SHA-256', encoded);
  const key = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('');
  const saved = JSON.parse(localStorage.getItem('diana.review.receipts') ?? '{}') as Record<string, string>;
  const request_id = saved[key] ?? crypto.randomUUID();
  saved[key] = request_id;
  localStorage.setItem('diana.review.receipts', JSON.stringify(saved));
  return { ...values, request_id };
}

export function sourceParam(source: Source) { return JSON.stringify(source); }
