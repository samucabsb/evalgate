import type { components } from "./schema";

export type MeResponse = components["schemas"]["MeResponse"];
export type RegisterRequest = components["schemas"]["RegisterRequest"];
export type LoginRequest = components["schemas"]["LoginRequest"];
export type ProjectResponse = components["schemas"]["ProjectResponse"];
export type ProjectCreatedResponse = components["schemas"]["ProjectCreatedResponse"];
export type ApiKeyResponse = components["schemas"]["ApiKeyResponse"];
export type ApiKeyCreatedResponse = components["schemas"]["ApiKeyCreatedResponse"];
export type DatasetResponse = components["schemas"]["DatasetResponse"];
export type DatasetListResponse = components["schemas"]["DatasetListResponse"];
export type CreateDatasetRequest = components["schemas"]["CreateDatasetRequest"];
export type RunResponse = components["schemas"]["RunResponse"];
export type RunListResponse = components["schemas"]["RunListResponse"];
export type CreateRunRequest = components["schemas"]["CreateRunRequest"];
export type CompareRequest = components["schemas"]["CompareRequest"];
export type CompareResponse = components["schemas"]["CompareResponse"];

export class ApiError extends Error {
  readonly status: number;
  readonly title: string;
  readonly detail: string;

  constructor(status: number, title: string, detail: string) {
    super(detail || title);
    this.status = status;
    this.title = title;
    this.detail = detail;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(path, {
    ...init,
    headers,
    credentials: "same-origin",
  });
  if (resp.status === 204) {
    return undefined as T;
  }
  const contentType = resp.headers.get("content-type") ?? "";
  if (!resp.ok) {
    if (contentType.includes("json")) {
      const body = (await resp.json()) as { title?: unknown; detail?: unknown };
      const title = typeof body.title === "string" ? body.title : "Request failed";
      const detail = typeof body.detail === "string" ? body.detail : "Please try again.";
      throw new ApiError(resp.status, title, detail);
    }
    throw new ApiError(resp.status, "Request failed", "Please try again.");
  }
  return (await resp.json()) as T;
}

export const api = {
  getMe: () => request<MeResponse>("/v1/me"),
  register: (payload: RegisterRequest) =>
    request<components["schemas"]["RegisterResponse"]>("/v1/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  login: (payload: LoginRequest) =>
    request<components["schemas"]["LoginResponse"]>("/v1/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  logout: () => request<void>("/v1/auth/logout", { method: "POST" }),
  deleteMe: () => request<void>("/v1/me", { method: "DELETE" }),

  listProjects: () => request<ProjectResponse[]>("/v1/projects"),
  createProject: (payload: components["schemas"]["CreateProjectRequest"]) =>
    request<ProjectCreatedResponse>("/v1/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listApiKeys: () => request<ApiKeyResponse[]>("/v1/api-keys"),
  createApiKey: (payload: components["schemas"]["CreateApiKeyRequest"]) =>
    request<ApiKeyCreatedResponse>("/v1/api-keys", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  revokeApiKey: (keyId: string) =>
    request<void>(`/v1/api-keys/${encodeURIComponent(keyId)}`, { method: "DELETE" }),

  listDatasets: (limit = 20, cursor?: string) => {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    return request<DatasetListResponse>(`/v1/datasets?${q.toString()}`);
  },
  createDataset: (payload: CreateDatasetRequest) =>
    request<DatasetResponse>("/v1/datasets", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listRuns: (limit = 10, cursor?: string) => {
    const q = new URLSearchParams({ limit: String(limit) });
    if (cursor) q.set("cursor", cursor);
    return request<RunListResponse>(`/v1/runs?${q.toString()}`);
  },
  createRun: (payload: CreateRunRequest) =>
    request<RunResponse>("/v1/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  compareRuns: (payload: CompareRequest) =>
    request<CompareResponse>("/v1/compare", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
