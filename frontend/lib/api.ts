// Server-side API access (React Server Components). The browser uses relative /api/* URLs,
// which next.config.ts proxies to the backend.
import { cookies } from "next/headers";

const API = process.env.API_URL ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit & { revalidate?: number }): Promise<T> {
  const jar = await cookies();
  const session = jar.get("pgr_session")?.value;
  const res = await fetch(`${API}${path}`, {
    ...init,
    headers: { ...(init?.headers ?? {}), ...(session ? { Cookie: `pgr_session=${session}` } : {}) },
    cache: init?.revalidate ? "force-cache" : "no-store",
    next: init?.revalidate ? { revalidate: init.revalidate } : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      msg = (await res.json()).detail ?? msg;
    } catch {}
    throw new ApiError(res.status, typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json() as Promise<T>;
}

export async function apiOrNull<T>(path: string): Promise<T | null> {
  try {
    return await api<T>(path);
  } catch (e) {
    if (e instanceof ApiError && (e.status === 401 || e.status === 404)) return null;
    throw e;
  }
}
