import { cookies } from "next/headers";

export async function serverApi<T>(path: string): Promise<T> {
  const token = (await cookies()).get("jarvis_token")?.value;
  if (!token) throw new Error("Sign in is required.");
  if (!/^[A-Za-z0-9_/?=&.-]+$/.test(path)) throw new Error("Invalid API path.");
  const response = await fetch(`http://127.0.0.1:8000/api/${path}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) throw new Error(`JARVIS API returned ${response.status}.`);
  return (await response.json()) as T;
}
