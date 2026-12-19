import { NextRequest, NextResponse } from "next/server";

const COOKIE = "jarvis_token";

export async function POST(request: NextRequest) {
  const body: unknown = await request.json().catch(() => null);
  const token =
    typeof body === "object" && body !== null && "token" in body &&
    typeof body.token === "string"
      ? body.token.trim()
      : "";
  if (!token || token.length > 4096) {
    return NextResponse.json({ error: "Enter the local API token." }, { status: 400 });
  }
  try {
    const response = await fetch("http://127.0.0.1:8000/api/ping", {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) {
      return NextResponse.json({ error: "That token was not accepted." }, { status: 401 });
    }
  } catch {
    return NextResponse.json(
      { error: "JARVIS API is offline. Start the backend, then try again." },
      { status: 502 },
    );
  }
  const result = NextResponse.json({ ok: true });
  result.cookies.set(COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: false,
    path: "/",
    maxAge: 60 * 60 * 24 * 30,
  });
  return result;
}
