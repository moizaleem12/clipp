import type {
  BackendErrorResponse,
  BackendProject,
  CreateProjectRequest,
  CreateProjectResponse,
  HealthResponse,
  ListProjectsResponse,
} from "@/src/types/api";

const DEFAULT_API_BASE_URL = "http://localhost:8000";

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  const base = configured && configured.length > 0 ? configured : DEFAULT_API_BASE_URL;
  return base.replace(/\/+$/, "");
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: unknown;

  constructor(message: string, status = 0, code = "api_error", details?: unknown) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function extractErrorMessage(payload: BackendErrorResponse | null, status: number): {
  message: string;
  code: string;
  details?: unknown;
} {
  const errorObj = payload?.error;
  if (errorObj) {
    const firstDetailMsg = Array.isArray(errorObj.details)
      ? errorObj.details.find((item) => typeof item?.msg === "string")?.msg
      : undefined;
    return {
      message: firstDetailMsg || errorObj.message || `Request failed with status ${status}.`,
      code: errorObj.code || "http_error",
      details: errorObj.details,
    };
  }
  return {
    message: `Request failed with status ${status}.`,
    code: "http_error",
  };
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;

  try {
    response = await fetch(url, {
      ...init,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...init?.headers,
      },
    });
  } catch {
    throw new ApiClientError(
      "Could not reach the Cliploom backend API. Make sure the FastAPI server is running.",
      0,
      "network_error",
    );
  }

  let parsedBody: unknown = null;
  try {
    parsedBody = await response.json();
  } catch {
    parsedBody = null;
  }

  if (!response.ok) {
    const { message, code, details } = extractErrorMessage(
      parsedBody as BackendErrorResponse | null,
      response.status,
    );
    throw new ApiClientError(message, response.status, code, details);
  }

  return parsedBody as T;
}

export function checkHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/v1/health", { method: "GET" });
}

export function listProjects(): Promise<ListProjectsResponse> {
  return requestJson<ListProjectsResponse>("/api/v1/projects", { method: "GET" });
}

export function getProject(projectId: string): Promise<BackendProject> {
  return requestJson<BackendProject>(
    `/api/v1/projects/${encodeURIComponent(projectId)}`,
    { method: "GET" },
  );
}

export function createProject(payload: CreateProjectRequest): Promise<CreateProjectResponse> {
  return requestJson<CreateProjectResponse>("/api/v1/projects", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
