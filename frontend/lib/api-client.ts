// All API calls go to the same origin and are proxied to the backend by the Next.js
// rewrite in next.config.mjs. Same-origin requests let the browser attach the httpOnly
// session cookies set by the API; no token is ever readable from JavaScript.
const API_BASE_URL = "/api/v1";

// Required by the API on cookie-authenticated, state-changing requests (CSRF defence).
const CSRF_HEADERS = { "X-Requested-With": "radar-web" };

export interface ApiResponse<T = any> {
  data?: T;
  error?: string;
  status: number;
  /** Total matching rows for paginated list endpoints (X-Total-Count header). */
  total?: number;
}

let refreshInFlight: Promise<boolean> | null = null;

/** Rotates the session via the httpOnly refresh cookie. Concurrent callers share one request. */
export function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = fetch(`${API_BASE_URL}/auth/refresh`, {
      method: "POST",
      credentials: "same-origin",
      headers: CSRF_HEADERS,
    })
      .then((res) => res.ok)
      .catch(() => false)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

function redirectToLogin() {
  if (typeof window === "undefined") return;
  localStorage.removeItem("radar_user");
  if (!window.location.pathname.startsWith("/login")) {
    window.location.href = "/login?expired=1";
  }
}

function formatError(data: any, status: number): string {
  if (typeof data?.detail === "string") return data.detail;
  if (Array.isArray(data?.detail)) {
    // Format FastAPI/Pydantic validation errors into human-readable strings
    return data.detail
      .map((item: any) => {
        const loc = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : "";
        const msg = item.msg || JSON.stringify(item);
        return loc ? `${loc}: ${msg}` : msg;
      })
      .join("; ");
  }
  if (data?.detail && typeof data.detail === "object") return JSON.stringify(data.detail);
  if (typeof data?.message === "string") return data.message;
  return `Request failed with status ${status}`;
}

export async function fetchApi<T = any>(
  endpoint: string,
  options: RequestInit = {},
  _retried = false
): Promise<ApiResponse<T>> {
  const headers: HeadersInit = {
    "Content-Type": "application/json",
    ...CSRF_HEADERS,
    ...(options.headers || {}),
  };

  try {
    const res = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...options,
      headers,
      credentials: "same-origin",
    });

    if (res.status === 204) {
      return { status: 204 };
    }

    const data = await res.json().catch(() => null);

    if (!res.ok) {
      // Access cookie expired: rotate once via the refresh cookie, then retry.
      const isAuthEndpoint = endpoint.startsWith("/auth/login") || endpoint.startsWith("/auth/refresh");
      if (res.status === 401 && !isAuthEndpoint && typeof window !== "undefined") {
        if (!_retried && (await refreshSession())) {
          return fetchApi<T>(endpoint, options, true);
        }
        redirectToLogin();
      }
      return { error: formatError(data, res.status), status: res.status };
    }

    const totalHeader = res.headers.get("X-Total-Count");
    const total = totalHeader !== null && totalHeader !== "" ? Number(totalHeader) : undefined;
    return { data, status: res.status, total: Number.isFinite(total) ? total : undefined };
  } catch (err: any) {
    return {
      error: err.message || "Network error. Failed to reach RADAR backend.",
      status: 0,
    };
  }
}
