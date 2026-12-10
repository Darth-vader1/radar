import { fetchApi } from "@/lib/api-client";

// Session tokens live only in httpOnly cookies managed by the API. The profile below is a
// display cache (name, email, roles); it grants nothing and is re-fetched after login.

export interface UserProfile {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_verified: boolean;
  roles: { id: string; name: string; description: string | null }[];
}

const PROFILE_KEY = "radar_user";

export function getStoredUser(): UserProfile | null {
  if (typeof window === "undefined") return null;
  const userJson = localStorage.getItem(PROFILE_KEY);
  if (!userJson) return null;
  try {
    return JSON.parse(userJson);
  } catch {
    return null;
  }
}

export function setStoredUser(user: UserProfile) {
  if (typeof window === "undefined") return;
  localStorage.setItem(PROFILE_KEY, JSON.stringify(user));
}

export function clearStoredSession() {
  if (typeof window === "undefined") return;
  localStorage.removeItem(PROFILE_KEY);
  localStorage.removeItem("radar_token"); // legacy key from before cookie sessions
}

/** Revokes the server-side session and clears auth cookies. */
export async function logout(): Promise<void> {
  try {
    await fetchApi("/auth/logout", { method: "POST" });
  } finally {
    clearStoredSession();
  }
}
