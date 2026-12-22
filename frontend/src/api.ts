export type Mode = "report" | "market" | "free";

export type Health = { ok: boolean; mock: boolean; model: string };

export type Position = {
  symbol: string;
  sector: string;
  quantity: number;
  invested: number;
  weight_pct: number;
};

export type Summary = {
  total_invested: number;
  security_count: number;
  sector_count: number;
  purchase_count: number;
  positions: Position[];
  sectors: { name: string; invested: number; weight_pct: number }[];
  top_position: { symbol: string; weight_pct: number };
  top_sector: { name: string; weight_pct: number };
  top3_weight_pct: number;
};

export type Counters = { llm_calls: number; tokens: number; search_credits: number };

export type RunEvent = {
  seq: number;
  type: string;
  elapsed: number;
  counters: Counters;
  [key: string]: any;
};

export type Result = { kind: "report" | "answer"; markdown: string };

export class ApiError extends Error {
  problems: string[];
  constructor(message: string, problems: string[] = []) {
    super(message);
    this.problems = problems;
  }
}

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new ApiError("The API is not reachable. Is the backend running on port 8000?");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = body.message ?? body.detail ?? `Error ${response.status}`;
    throw new ApiError(typeof message === "string" ? message : JSON.stringify(message), body.problems ?? []);
  }
  return body as T;
}

const json = (data: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});

export const api = {
  health: () => call<Health>("/api/health"),
  portfolios: () => call<{ name: string }[]>("/api/portfolios"),
  portfolio: (name: string) => call<Summary>(`/api/portfolios/${encodeURIComponent(name)}`),
  validate: (holdings: unknown) => call<Summary>("/api/portfolios/validate", json(holdings)),
  start: (body: {
    mode: Mode;
    portfolio?: string;
    holdings?: unknown[];
    question?: string;
    instruction?: string;
  }) => call<{ id: string }>("/api/runs", json(body)),
  cancel: (id: string) => call<{ ok: boolean }>(`/api/runs/${id}/cancel`, { method: "POST" }),
  result: (id: string) => call<Result>(`/api/runs/${id}/result`),
  events: (id: string) => new EventSource(`/api/runs/${id}/events`),
  downloadUrl: (id: string) => `/api/runs/${id}/report.md`,
};

export const money = (v: number) =>
  v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
export const pct = (v: number) => `${v.toFixed(2)}%`;
