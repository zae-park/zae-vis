// Using zaevis from a browser on another device (step 1 of "cloud · browser access", see docs/remote.md).
//
// Off by default: the server answers only this machine (127.0.0.1, local Host and Origin).
// With `config.remote.enabled`, requests that come from elsewhere must carry the access token:
//   - "from elsewhere" = the socket is not loopback, OR a proxy header is present (Tailscale Serve,
//     cloudflared, ngrok … connect from localhost but add X-Forwarded-For / Cf-Connecting-Ip), OR the
//     Host is not a local name. The desktop app (plain 127.0.0.1, no proxy headers) is unaffected.
//   - the token: `Authorization: Bearer <token>` (CLI, scripts), or the session cookie a browser gets
//     from POST /api/login {token}. The cookie holds an HMAC of the token, so rotating the token signs
//     every browser out. HttpOnly, SameSite=Strict, Secure behind HTTPS.
//   - Host names other than localhost must be listed in `remote.hosts` (keeps the DNS-rebinding guard).
// The token lives in secrets.json (0600) as "remote:token" and never goes out through the API.

import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import type { IncomingMessage } from "node:http";
import { getSecret, setSecret } from "./rerank.ts";

export type RemoteSetting = {
  enabled: boolean;
  /** Host names (or IPs) a browser may use, e.g. "mybox.tail1234.ts.net". Lowercase, no port. */
  hosts: string[];
  /** "loopback": listen on 127.0.0.1 only, for a tunnel on this machine (recommended). "all": every interface (LAN, plain http). */
  bind: "loopback" | "all";
};

export const DEFAULT_REMOTE: RemoteSetting = { enabled: false, hosts: [], bind: "loopback" };
const TOKEN_KEY = "remote:token";
export const COOKIE = "zaevis_auth";

const HOST_RE = /^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$|^\d{1,3}(\.\d{1,3}){3}$/;

export function normalizeRemote(raw: unknown): RemoteSetting {
  const r = (raw && typeof raw === "object" ? raw : {}) as Partial<Record<keyof RemoteSetting, unknown>>;
  const hosts = Array.isArray(r.hosts)
    ? [...new Set(r.hosts.filter((h): h is string => typeof h === "string").map((h) => h.trim().toLowerCase().replace(/:\d+$/, "")).filter((h) => HOST_RE.test(h)))]
    : [];
  return { enabled: r.enabled === true, hosts, bind: r.bind === "all" ? "all" : "loopback" };
}

/** The address to listen on. */
export const bindAddress = (r: RemoteSetting): string => (r.enabled && r.bind === "all" ? "0.0.0.0" : "127.0.0.1");

// ── token ──────────────────────────────────────────────────────────────────────

export const remoteToken = (): string | null => getSecret(TOKEN_KEY);

/** Makes (or replaces) the access token. Returns it — the only time it is shown. */
export function newRemoteToken(): string {
  const t = randomBytes(24).toString("base64url");
  setSecret(TOKEN_KEY, t);
  return t;
}

export const tokenHint = (t: string | null): string | null => (t ? `…${t.slice(-4)}` : null);

const sessionValue = (token: string): string => createHmac("sha256", token).update("zaevis-session-v1").digest("base64url");

function same(a: string, b: string): boolean {
  const x = Buffer.from(a);
  const y = Buffer.from(b);
  return x.length === y.length && timingSafeEqual(x, y);
}

// ── who is asking ──────────────────────────────────────────────────────────────

const LOCAL_HOST_NAME = /^(localhost|127\.0\.0\.1|\[::1\])$/;
const PROXY_HEADERS = ["x-forwarded-for", "x-forwarded-host", "forwarded", "cf-connecting-ip", "x-real-ip", "tailscale-user-login"];

export const hostName = (host: string | undefined): string => (host ?? "").trim().toLowerCase().replace(/:\d+$/, "");

/** The Host header is acceptable: a local name always, a listed one when remote access is on. */
export function hostAllowed(host: string | undefined, r: RemoteSetting): boolean {
  const name = hostName(host);
  return LOCAL_HOST_NAME.test(name) || (r.enabled && r.hosts.includes(name));
}

/** An Origin a browser may send on writes: local, or https/http on a listed host. */
export function originAllowed(origin: string, r: RemoteSetting): boolean {
  if (/^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/.test(origin)) return true;
  if (!r.enabled) return false;
  try {
    const u = new URL(origin);
    return (u.protocol === "https:" || u.protocol === "http:") && r.hosts.includes(u.hostname.toLowerCase());
  } catch {
    return false;
  }
}

function loopbackSocket(req: IncomingMessage): boolean {
  const a = req.socket.remoteAddress ?? "";
  return a === "127.0.0.1" || a === "::1" || a === "::ffff:127.0.0.1";
}

/** The request comes from another device (directly or through a proxy on this machine). */
export function fromElsewhere(req: IncomingMessage): boolean {
  return !loopbackSocket(req) || PROXY_HEADERS.some((h) => req.headers[h] !== undefined) || !LOCAL_HOST_NAME.test(hostName(req.headers.host));
}

function cookieValue(req: IncomingMessage, name: string): string | null {
  for (const part of (req.headers.cookie ?? "").split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return v.join("=");
  }
  return null;
}

/** Carries the token (Bearer) or a valid session cookie. */
export function authorized(req: IncomingMessage, token: string | null): boolean {
  if (!token) return false;
  const auth = req.headers.authorization;
  if (typeof auth === "string" && /^Bearer\s+/i.test(auth) && same(auth.replace(/^Bearer\s+/i, "").trim(), token)) return true;
  const c = cookieValue(req, COOKIE);
  return c !== null && same(c, sessionValue(token));
}

/** Requests that never need the token: the web app's own files and the sign-in endpoints. */
export function publicPath(method: string | undefined, pathname: string): boolean {
  if (!pathname.startsWith("/api/") && pathname !== "/api") return method === "GET" || method === "HEAD";
  return pathname === "/api/auth" || (method === "POST" && (pathname === "/api/login" || pathname === "/api/logout"));
}

/** What the gate decides for one request. */
export function gate(req: IncomingMessage, pathname: string, r: RemoteSetting, token: string | null): "ok" | "unauthorized" {
  if (!r.enabled || !fromElsewhere(req) || publicPath(req.method, pathname)) return "ok";
  return authorized(req, token) ? "ok" : "unauthorized";
}

export const behindHttps = (req: IncomingMessage): boolean =>
  (req.socket as { encrypted?: boolean }).encrypted === true || String(req.headers["x-forwarded-proto"] ?? "").split(",")[0].trim() === "https";

export function sessionCookie(req: IncomingMessage, token: string): string {
  return `${COOKIE}=${sessionValue(token)}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${60 * 60 * 24 * 30}${behindHttps(req) ? "; Secure" : ""}`;
}

export const clearCookie = (req: IncomingMessage): string => `${COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0${behindHttps(req) ? "; Secure" : ""}`;

// ── sign-in attempts ───────────────────────────────────────────────────────────

/** Slows guessing: after `max` wrong tokens from one address in `windowMs`, refuse until the window passes. */
export class LoginLimiter {
  private readonly fails = new Map<string, number[]>();
  private readonly max: number;
  private readonly windowMs: number;
  private readonly now: () => number;
  constructor(max = 5, windowMs = 10 * 60_000, now: () => number = Date.now) {
    this.max = max;
    this.windowMs = windowMs;
    this.now = now;
  }

  private recent(key: string): number[] {
    const cut = this.now() - this.windowMs;
    const list = (this.fails.get(key) ?? []).filter((t) => t > cut);
    if (list.length) this.fails.set(key, list);
    else this.fails.delete(key);
    return list;
  }

  blocked(key: string): boolean {
    return this.recent(key).length >= this.max;
  }

  fail(key: string): void {
    this.fails.set(key, [...this.recent(key), this.now()]);
  }

  clear(key: string): void {
    this.fails.delete(key);
  }
}

/** The address a sign-in attempt is counted under: the client behind the proxy when there is one. */
export function clientKey(req: IncomingMessage): string {
  const fwd = req.headers["cf-connecting-ip"] ?? req.headers["x-forwarded-for"];
  const first = (Array.isArray(fwd) ? fwd[0] : fwd)?.split(",")[0].trim();
  return first || req.socket.remoteAddress || "?";
}

export function checkLogin(given: unknown, token: string | null): boolean {
  return typeof given === "string" && token !== null && same(given.trim(), token);
}
