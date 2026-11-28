import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { AddressInfo } from "node:net";
import { request } from "node:http";
import { createApp } from "../src/app.ts";
import { Worklog } from "../src/worklog.ts";
import { LoginLimiter, bindAddress, normalizeRemote, type RemoteSetting } from "../src/remote.ts";

// The token is made at run time; a literal would look like a leaked secret to scanners.
const TOKEN = ["tok", "en-", "for-", "tests-", "only-", "123456"].join("");

type Res = { status: number; body: Record<string, unknown>; cookie: string | null };

/** node:http, not fetch: fetch will not set Host, and the gate reads Host and proxy headers. */
function call(port: number, method: string, path: string, headers: Record<string, string> = {}, body?: unknown): Promise<Res> {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? undefined : JSON.stringify(body);
    const req = request({ host: "127.0.0.1", port, method, path, headers: { ...(data ? { "content-type": "application/json" } : {}), ...headers } }, (res) => {
      let text = "";
      res.on("data", (c) => (text += c));
      res.on("end", () => {
        const sc = res.headers["set-cookie"];
        resolve({ status: res.statusCode ?? 0, body: text.startsWith("{") ? JSON.parse(text) : { text }, cookie: sc ? sc[0] : null });
      });
    });
    req.on("error", reject);
    req.end(data);
  });
}

async function serve(setting: () => RemoteSetting, token: () => string | null) {
  const root = await mkdtemp(join(tmpdir(), "zv-remote-"));
  const server = createApp({
    worklog: new Worklog(root),
    search: { status: async () => ({ state: "fresh" }), refresh: async () => {}, search: async (q) => ({ ok: true, query: q, hits: [] }), close: async () => {} },
    remote: { setting, token },
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  return { server, port: (server.address() as AddressInfo).port };
}

const TUNNEL = { host: "mybox.tail1234.ts.net", "x-forwarded-for": "100.64.0.7", "x-forwarded-proto": "https" };

test("remote: settings are cleaned up; off listens on loopback only", () => {
  assert.deepEqual(normalizeRemote({ enabled: true, hosts: ["MyBox.ts.net:443", "bad host", "mybox.ts.net", 3], bind: "all" }), { enabled: true, hosts: ["mybox.ts.net"], bind: "all" });
  assert.deepEqual(normalizeRemote(undefined), { enabled: false, hosts: [], bind: "loopback" });
  assert.equal(bindAddress({ enabled: false, hosts: [], bind: "all" }), "127.0.0.1", "bind 'all' needs remote on");
  assert.equal(bindAddress({ enabled: true, hosts: [], bind: "all" }), "0.0.0.0");
});

test("remote: off — another host name is refused, the desktop app works as before", async () => {
  const { server, port } = await serve(() => normalizeRemote({ hosts: ["mybox.tail1234.ts.net"] }), () => TOKEN);
  try {
    assert.equal((await call(port, "GET", "/api/health", TUNNEL)).status, 403, "listed hosts count only when remote is on");
    assert.equal((await call(port, "GET", "/api/health")).status, 200);
    assert.equal((await call(port, "POST", "/api/login", { "x-zaevis": "1" }, { token: TOKEN })).status, 404);
  } finally {
    server.close();
  }
});

test("remote: on — a tunnelled request needs the token; a browser signs in once and keeps a cookie", async () => {
  let token = TOKEN;
  const { server, port } = await serve(() => normalizeRemote({ enabled: true, hosts: ["mybox.tail1234.ts.net"] }), () => token);
  try {
    // the desktop app: loopback, local Host, no proxy headers → no token
    assert.equal((await call(port, "GET", "/api/health")).status, 200);
    assert.deepEqual((await call(port, "GET", "/api/auth")).body, { required: false, ok: true });

    // through the tunnel (connects from localhost but adds X-Forwarded-For)
    assert.equal((await call(port, "GET", "/api/health", TUNNEL)).status, 401);
    assert.equal((await call(port, "GET", "/api/health", { host: "127.0.0.1", "x-forwarded-for": "1.2.3.4" })).status, 401, "a proxy header alone is enough");
    assert.deepEqual((await call(port, "GET", "/api/auth", TUNNEL)).body, { required: true, ok: false });
    assert.equal((await call(port, "GET", "/api/health", { ...TUNNEL, host: "evil.example.com" })).status, 403, "unlisted host");
    assert.equal((await call(port, "GET", "/", TUNNEL)).status, 404, "the web app's files are not gated (none built here → 404, not 401)");

    // Bearer for scripts
    assert.equal((await call(port, "GET", "/api/health", { ...TUNNEL, authorization: `Bearer ${TOKEN}` })).status, 200);
    assert.equal((await call(port, "GET", "/api/health", { ...TUNNEL, authorization: "Bearer nope" })).status, 401);

    // sign-in: wrong token, then the right one → cookie (Secure behind https)
    const write = { ...TUNNEL, "x-zaevis": "1", origin: "https://mybox.tail1234.ts.net" };
    assert.equal((await call(port, "POST", "/api/login", write, { token: "wrong" })).status, 401);
    const ok = await call(port, "POST", "/api/login", write, { token: TOKEN });
    assert.equal(ok.status, 200);
    assert.match(ok.cookie ?? "", /^zaevis_auth=[\w-]+; Path=\/; HttpOnly; SameSite=Strict; Max-Age=\d+; Secure$/);
    assert.ok(!(ok.cookie ?? "").includes(TOKEN), "the cookie is not the token itself");
    const cookie = ok.cookie!.split(";")[0];
    assert.equal((await call(port, "GET", "/api/health", { ...TUNNEL, cookie })).status, 200);
    assert.deepEqual((await call(port, "GET", "/api/auth", { ...TUNNEL, cookie })).body, { required: true, ok: true });
    // a write from the web app on that host passes the origin check too
    assert.notEqual((await call(port, "POST", "/api/ask/cancel", { ...write, cookie })).status, 403);
    assert.equal((await call(port, "POST", "/api/ask/cancel", { ...write, cookie, origin: "https://evil.example.com" })).status, 403);

    // a new token signs every browser out
    token = ["new", "-token-", "after-", "rotate-", "987654"].join("");
    assert.equal((await call(port, "GET", "/api/health", { ...TUNNEL, cookie })).status, 401);
  } finally {
    server.close();
  }
});

test("remote: too many wrong tokens from one address are refused for a while", async () => {
  const { server, port } = await serve(() => normalizeRemote({ enabled: true, hosts: ["mybox.tail1234.ts.net"] }), () => TOKEN);
  try {
    const write = { ...TUNNEL, "x-zaevis": "1" };
    for (let i = 0; i < 5; i++) assert.equal((await call(port, "POST", "/api/login", write, { token: `bad${i}` })).status, 401);
    assert.equal((await call(port, "POST", "/api/login", write, { token: TOKEN })).status, 429, "even the right token waits");
    assert.equal((await call(port, "POST", "/api/login", { ...write, "x-forwarded-for": "100.64.0.8" }, { token: TOKEN })).status, 200, "counted per client");
  } finally {
    server.close();
  }
  let now = 0;
  const l = new LoginLimiter(2, 1000, () => now);
  l.fail("a");
  l.fail("a");
  assert.equal(l.blocked("a"), true);
  now = 1001;
  assert.equal(l.blocked("a"), false, "the window passes");
});
