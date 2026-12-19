// HTTP API for the Flutter front-end. Binds to loopback only; see main.ts.

import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { createWriteStream, existsSync } from "node:fs";
import { mkdir, mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { basename, extname, join, normalize, sep } from "node:path";
import type { AskOutcome } from "./ask.ts";
import type { RefreshPhase, SearchBackend } from "./autorag.ts";
import type { HfStatus } from "./hf.ts";
import type { CollectProgress } from "./sources/index.ts";
import { AUDIO_EXT, audioForTranscript } from "./transcribe.ts";
import { contentDisposition } from "./files.ts";
import { normalizeAppearance, normalizeLanguage, type Appearance } from "./config.ts";
import { cleanSpeakerName, renameSpeakers, transcriptSpeakers } from "./diarize.ts";
import { freePath, safeStem, type Worklog } from "./worklog.ts";
import { localeFromHeader, runWithLocale, tr } from "./i18n.ts";
import { checkLogin, clearCookie, clientKey, fromElsewhere, gate, hostAllowed, LoginLimiter, originAllowed, sessionCookie, type RemoteSetting } from "./remote.ts";

export type CollectReportLike = Array<{ name: string; ok: boolean; days: string[]; note?: string; error?: string }>;

/** How a digest starts from the API: `launch` (opening the app) may skip it; `touched` = days the launch just collected. */
export type DigestStart = { launch?: boolean; touched?: string[] };
/** `done` settles when the run (and the index refresh after it) is over; it never goes out over HTTP. */
export type DigestStarted = { started: boolean; reason?: string; scope?: "daily" | "weekly"; done?: Promise<{ ok: boolean; report: string; changed?: boolean }> };

/** Opening the app: collect → index → daily digest, once, each step reported (GET/POST /api/launch). */
export type LaunchStep = { name: "collect" | "index" | "digest"; state: "pending" | "running" | "done" | "skipped" | "failed"; note?: string; startedAt?: string; finishedAt?: string };
export type LaunchRun = { startedAt: string; finishedAt?: string; steps: LaunchStep[] };

export type AppOptions = {
  worklog: Worklog;
  search: SearchBackend;
  webDir?: string | null; // built Flutter web app (app/build/web), served at "/"
  /** Browser access from other devices (remote.ts). Absent = local only. */
  remote?: { setting(): RemoteSetting; token(): string | null };
  /** Optional features; absent in minimal tests. */
  sources?: {
    list(): unknown[];
    collect(only?: string[], hooks?: { onProgress?: (p: CollectProgress) => void }): Promise<CollectReportLike>;
    update(name: string, patch: Record<string, unknown>): void;
    add(src: { name: string; command: string; description?: string }): void;
    remove(name: string): boolean;
    /** POST /api/sources/shell-history/enable-timestamps: adds `setopt EXTENDED_HISTORY` to the user's zshrc. */
    enableTimestamps?(): Promise<{ file: string; changed: boolean }>;
    /** A full collect (+ index) from the API counts as the daily run — so `daily --if-stale` does not repeat it. */
    recordDaily?(result: { ok: boolean; index: string }): void;
  };
  settings?: {
    get(): Promise<Record<string, unknown>>;
    update(patch: { dailyAt?: string; indexOnInject?: boolean; localEmbedding?: boolean; notifications?: boolean; startAtLogin?: boolean; speakers?: boolean; transcribeSpeed?: "quiet" | "fast"; hotkey?: string; appearance?: Appearance; language?: string; transcribeLanguage?: string; memoryPaths?: string[] }): Promise<Record<string, unknown>>;
    indexOnInject(): boolean;
  };
  /** Weekly digest: agents found on this machine and the run itself. */
  digest?: {
    status(): Promise<Record<string, unknown>>;
    update(patch: { subscriptionOnly?: boolean; agent?: string; model?: string; weekly?: boolean; daily?: boolean; review?: boolean; order?: string[]; skip?: string[] }): Promise<Record<string, unknown>>;
    /** Starts a run in the background (`daily`: collect, then the days since the last digest → log lines; `weekly`: the project look back). `started: false` with a reason when nothing can run. */
    run(scope?: "daily" | "weekly", how?: DigestStart): Promise<DigestStarted>;
    /** Review flow: proposals a run left for the user to approve. */
    proposals(): Promise<unknown[]>;
    proposal(id: string): Promise<unknown | null>;
    /** `apply` with a selection, or `dismiss`. Null when the proposal does not exist or is not pending. */
    act(id: string, body: Record<string, unknown>): Promise<Record<string, unknown> | null>;
  };
  /** "지식화 현황": collected → waiting → review → knowledge → reports, in one answer (knowledge.ts). */
  knowledge?: () => Promise<unknown>;
  /** "질문": an answer written from the top search passages by an agent the user has (see ask.ts). */
  ask?: {
    /** Agents, which one would answer, whether one is answering now, and the last answer. */
    status(): Promise<Record<string, unknown>>;
    /** `shown`: what the chat showed last ("[2]" → path). `force: "answer"` skips the router ("답 받기"). */
    run(q: string, topK?: number, conversationId?: string, extra?: { shown?: Array<{ n: number; path: string }>; force?: "answer" }): Promise<AskOutcome>;
    /** Stops the question in flight; false when none is running. Absent in tests that do not cancel. */
    cancel?(): boolean;
    /** One conversation with its turns, or null. */
    conversation(id: string): unknown | null;
    remove(id: string): boolean;
  };
  /** Optional OpenRouter re-ranking of search results. */
  rerank?: {
    status(): Record<string, unknown>;
    /** Saves setting/key (apiKey "" removes the key), rewrites AutoRAG's config, restarts the search child. */
    update(patch: { enabled?: boolean; model?: string; apiKey?: string }): Promise<Record<string, unknown>>;
    test(apiKey?: string): Promise<{ ok: boolean; message: string }>;
  };
  /** Local embedding daemon (semantic search); absent when minsync is not managed here. */
  embedding?: {
    status(): Promise<Record<string, unknown>>;
    /** Returns true when the daemon just became ready (caller re-indexes so vectors get built). */
    set(enabled: boolean): Promise<boolean>;
  };
  /** Korean morphological tokenizer (Kiwi) for BM25: status, child restart when it appears, rebuild bookkeeping (kiwi.ts). */
  tokenizer?: {
    sync(canRestart: boolean): Promise<Record<string, unknown>>;
    refreshed(force: boolean, ok: boolean): void;
  };
  /** Hugging Face login for speaker diarization. Absent in tests that do not exercise it. */
  hf?: {
    status(): HfStatus;
    login(): Promise<HfStatus>;
    check(): Promise<HfStatus>;
    logout(): HfStatus;
  };
  /** The chat's microphone: speech in a temporary file → text (voice.ts). Absent where whisperX cannot run. */
  voice?: {
    transcribe(file: string): Promise<string>;
  };
  /** Streaming ASR sessions (live chat / meeting draft) — see asr.ts and docs/asr.md. */
  asr?: {
    create(mode: "live" | "meeting", language?: string, name?: string): Promise<{ id: string; mode: string }>;
    push(id: string, pcm: Buffer): Promise<{ events: unknown[]; partial: string; text: string }>;
    stop(id: string): Promise<{ events: unknown[]; partial: string; text: string; draft?: string }>;
    cancel(id: string): Promise<boolean>;
  };
  audio?: {
    dir(): string;
    enqueue(file: string): void;
    /** Queues a speaker pass for a worklog-relative transcript path. Absent in tests that only upload. */
    relabel?(path: string): void;
    jobs(): unknown[];
    /** Stops a queued or running transcription. Absent in tests that only upload. */
    cancel?(file: string): boolean;
  };
  /** A .md/.txt under an extra indexed folder (absolute path). Worklog-relative paths stay on `worklog`. */
  indexedFile?: (path: string) => { path: string; markdown: string } | null;
  /** External AutoRAG datasources (Slack, Obsidian, GitHub …) — see datasources.ts. */
  datasources?: {
    /** Every template with its probe + config + what AutoRAG has loaded. */
    list(): Promise<unknown[]>;
    /** Creates/updates a connection in AutoRAG's config and restarts the search child. Throws on bad input (→ 400). */
    save(name: string, patch: Record<string, unknown>): Promise<{ enabled: boolean }>;
    remove(name: string): Promise<boolean>;
    /** The original behind an external hit ("/obsidian/default/노트.md"), when it is a local file. */
    file(path: string): Promise<{ path: string; markdown: string } | null>;
    /** Outcome of a `datasources` refresh phase (AutoRAG's result, or the error). */
    recordSync(result: unknown, error?: string): void;
  };
  /** Daily / weekly / monthly reports written by an agent from the period's records — see reports.ts. */
  reports?: {
    /** Setting, the run in progress, the last run per kind, every report on disk, default periods. */
    status(): Promise<Record<string, unknown>>;
    /** One report (`markdown` without its front matter), or null. */
    read(kind: string, period: string): Promise<Record<string, unknown> | null>;
    /** Saves a settings patch and returns the status. Throws on a bad value (→ 400). */
    update(patch: Record<string, unknown>): Promise<Record<string, unknown>>;
    /** Starts a run in the background; `started: false` with an error code and reason when it cannot. */
    run(kind: string, period?: string): Promise<{ started: boolean; status?: number; error?: string; reason?: string; kind?: string; period?: string; agent?: string }>;
  };
};

const MIME: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".png": "image/png",
  ".ico": "image/x-icon",
  ".svg": "image/svg+xml",
  ".wasm": "application/wasm",
  ".otf": "font/otf",
  ".ttf": "font/ttf",
};

// `flutter run -d chrome` serves the app from a random localhost port.
const LOCAL_ORIGIN = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/;
const LOCAL_HOST = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/;
const MAX_AUDIO = 1024 * 1024 * 1024; // 1 GB
const MAX_VOICE = 10 * 1024 * 1024; // about 5 minutes of 16 kHz mono WAV
const MAX_ASR_CHUNK = 2 * 1024 * 1024; // one PCM push (a few seconds of 16 kHz)

function send(res: ServerResponse, status: number, body: unknown): void {
  res.writeHead(status, { "content-type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(body));
}

/** null/false instead of a throw, for lookups whose argument came from the URL. */
function safe<T>(f: () => T): T | null {
  try {
    return f();
  } catch {
    return null;
  }
}

const notFound = (res: ServerResponse) => send(res, 404, { error: "not_found" });

class HttpError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function readJson(req: IncomingMessage, limit = 64 * 1024): Promise<Record<string, unknown>> {
  let body = "";
  for await (const chunk of req) {
    body += chunk;
    if (body.length > limit) throw new HttpError(413, tr("요청이 너무 큽니다", "The request is too large"));
  }
  if (!body) return {};
  const v = JSON.parse(body);
  return v && typeof v === "object" ? v : {};
}

async function readBuffer(req: IncomingMessage, limit: number): Promise<Buffer> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    const b = chunk as Buffer;
    size += b.length;
    if (size > limit) throw new HttpError(413, tr("요청이 너무 큽니다", "The request is too large"));
    chunks.push(b);
  }
  return Buffer.concat(chunks, size);
}

async function serveStatic(webDir: string, urlPath: string, res: ServerResponse): Promise<boolean> {
  const rel = normalize(decodeURIComponent(urlPath)).replace(/^([/\\])+/, "");
  let file = join(webDir, rel);
  if (!file.startsWith(webDir + sep) && file !== webDir) return false;
  try {
    if ((await stat(file)).isDirectory()) file = join(file, "index.html");
  } catch {
    file = join(webDir, "index.html"); // SPA fallback
  }
  try {
    const data = await readFile(file);
    res.writeHead(200, { "content-type": MIME[extname(file)] ?? "application/octet-stream" });
    res.end(data);
    return true;
  } catch {
    return false;
  }
}

export function createApp(opts: AppOptions): Server {
  const { worklog, search } = opts;
  let refreshing: Promise<unknown> | null = null;
  let lastRefresh: { finishedAt: string; ok: boolean; error?: string } | null = null;
  let collecting: Promise<unknown> | null = null;
  let lastCollect: { finishedAt: string; report: CollectReportLike; error?: string } | null = null;
  let progress: CollectProgress | null = null;

  function startRefresh(force: boolean, phases?: RefreshPhase[]): void {
    if (refreshing) return;
    const external = phases?.includes("datasources") ?? true; // a full refresh syncs the external connections too
    refreshing = search
      .refresh(force, phases)
      .then((result) => {
        lastRefresh = { finishedAt: new Date().toISOString(), ok: true };
        opts.tokenizer?.refreshed(force, true);
        if (external) opts.datasources?.recordSync(result);
      })
      .catch((err: unknown) => {
        const error = String((err as Error)?.message ?? err);
        lastRefresh = { finishedAt: new Date().toISOString(), ok: false, error };
        opts.tokenizer?.refreshed(force, false);
        if (external) opts.datasources?.recordSync(null, error);
      })
      .finally(() => {
        refreshing = null;
      });
  }


  /** A collect (+ index) in the background; joins the one in progress. Settles when both are over. */
  function startCollect(only: string[] | undefined, withIndex: boolean, onCollected?: () => void): Promise<unknown> {
    if (collecting) return collecting;
    if (!opts.sources) return Promise.resolve();
    const srcs = opts.sources;
    const full = !only || only.length === 0;
    collecting = (async () => {
      let report: CollectReportLike | null = null;
      try {
        report = await srcs.collect(only, { onProgress: (p) => (progress = p) });
        lastCollect = { finishedAt: new Date().toISOString(), report };
        onCollected?.();
      } catch (err) {
        lastCollect = { finishedAt: new Date().toISOString(), report: [], error: String((err as Error)?.message ?? err) };
      }
      let index = "건너뜀";
      if (withIndex && report) {
        const now = new Date().toISOString();
        const steps = (progress?.steps ?? []).map((s) => (s.state === "running" ? { ...s, state: "done" as const } : s));
        progress = {
          startedAt: progress?.startedAt ?? now,
          beat: now,
          outputAt: now,
          current: { name: "index", title: tr("검색 색인", "Search index"), line: tr("모은 기록을 검색에 넣는 중", "Adding the collected records to search"), fraction: null },
          steps: [...steps, { name: "index", title: tr("검색 색인", "Search index"), state: "running", line: tr("모은 기록을 검색에 넣는 중", "Adding the collected records to search"), since: now }],
        };
        startRefresh(false);
        const beat = setInterval(() => {
          if (!progress) return;
          const t = new Date().toISOString();
          progress = { ...progress, beat: t, outputAt: t };
        }, 5000);
        try {
          await refreshing;
        } finally {
          clearInterval(beat);
        }
        index = lastRefresh?.ok ? "완료" : `실패: ${lastRefresh?.error ?? "?"}`;
      }
      if (full && report) srcs.recordDaily?.({ ok: report.every((r) => r.ok), index });
    })().finally(() => {
      collecting = null;
      progress = null;
    });
    return collecting;
  }

  // ── opening the app: collect → index → daily digest, once (GET/POST /api/launch) ──
  let launch: LaunchRun | null = null;
  let launching: Promise<void> | null = null;

  function step(name: LaunchStep["name"], patch: Partial<LaunchStep>): void {
    if (!launch) return;
    const now = new Date().toISOString();
    launch.steps = launch.steps.map((s) =>
      s.name !== name ? s : { ...s, ...patch, ...(patch.state === "running" ? { startedAt: now } : patch.state && patch.state !== "pending" ? { finishedAt: now } : {}) },
    );
  }

  function startLaunch(): void {
    if (launching) return;
    launch = {
      startedAt: new Date().toISOString(),
      steps: (["collect", "index", "digest"] as const).map((name) => ({ name, state: "pending" as const })),
    };
    launching = (async () => {
      let touched: string[] = [];
      if (opts.sources) {
        step("collect", { state: "running" });
        const before = lastCollect;
        // the collect (and the index right after it) of POST /collect, joined if one is running
        await startCollect(undefined, true, () => {
          step("collect", { state: "done" });
          step("index", { state: "running" });
        });
        const c = lastCollect !== before ? lastCollect : null;
        const report = c?.report ?? [];
        touched = [...new Set(report.flatMap((r) => r.days ?? []))].sort();
        const failed = report.filter((r) => !r.ok).length;
        step(
          "collect",
          c?.error
            ? { state: "failed", note: c.error }
            : { state: "done", note: `${touched.length ? tr(`${touched.length}일 치 새 기록`, `new records for ${touched.length} day(s)`) : tr("새 기록 없음", "no new records")}${failed ? tr(` · 실패 ${failed}개`, ` · ${failed} failed`) : ""}` },
        );
        step("index", c && !c.error ? (lastRefresh?.ok ? { state: "done" } : { state: "failed", note: lastRefresh?.error ?? "" }) : { state: "skipped" });
      } else {
        step("collect", { state: "skipped" });
        step("index", { state: "skipped" });
      }
      if (!opts.digest) return step("digest", { state: "skipped" });
      step("digest", { state: "running" });
      try {
        const r = await opts.digest.run("daily", { launch: true, touched });
        if (!r.started || !r.done) return step("digest", { state: "skipped", note: r.reason });
        const d = await r.done;
        step("digest", { state: d.ok ? "done" : "failed", note: d.report.split("\n").find((l) => l.trim()) ?? "" });
      } catch (err) {
        step("digest", { state: "failed", note: String((err as Error)?.message ?? err) });
      }
    })()
      .catch(() => {})
      .finally(() => {
        if (launch) launch.finishedAt = new Date().toISOString();
        launching = null;
      });
  }

  const remote = opts.remote ?? { setting: (): RemoteSetting => ({ enabled: false, hosts: [], bind: "loopback" }), token: () => null };
  const logins = new LoginLimiter();

  // Every response (and work it starts) speaks the app's screen language, sent as Accept-Language.
  return createServer((req, res) => runWithLocale(localeFromHeader(req.headers["accept-language"]), () => handle(req, res)));

  async function handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    const origin = req.headers.origin;
    const rs = remote.setting();
    if (origin && LOCAL_ORIGIN.test(origin)) {
      res.setHeader("access-control-allow-origin", origin);
      res.setHeader("vary", "origin");
      res.setHeader("access-control-allow-headers", "content-type, x-zaevis");
      res.setHeader("access-control-allow-methods", "GET, POST, PUT, DELETE, OPTIONS");
    }
    // Only this machine may talk to the server: reject other sites (CSRF) and rebound host names.
    // With remote access on, the listed host names are accepted too (remote.ts) — behind the token.
    if (!hostAllowed(req.headers.host, rs)) return send(res, 403, { error: "forbidden_host" });
    if (req.method !== "GET" && req.method !== "OPTIONS") {
      if (origin && !originAllowed(origin, rs)) return send(res, 403, { error: "forbidden_origin" });
      if (req.headers["x-zaevis"] !== "1") return send(res, 403, { error: "missing_x_zaevis_header" });
    }
    if (req.method === "OPTIONS") {
      res.writeHead(204);
      res.end();
      return;
    }

    const url = new URL(req.url ?? "/", "http://localhost");
    const parts = url.pathname.split("/").filter(Boolean).map(decodeURIComponent);

    // ── remote access: sign-in, and the token gate for requests from other devices ──
    if (url.pathname === "/api/auth" && req.method === "GET") {
      const required = rs.enabled && fromElsewhere(req);
      return send(res, 200, { required, ok: !required || gate(req, "/api/", rs, remote.token()) === "ok" });
    }
    if (url.pathname === "/api/login" && req.method === "POST") {
      if (!rs.enabled) return send(res, 404, { error: "remote_off" });
      const key = clientKey(req);
      if (logins.blocked(key)) return send(res, 429, { error: "too_many_attempts", message: tr("잘못된 토큰을 여러 번 넣었습니다. 10분 뒤 다시 시도하세요.", "Too many wrong tokens. Try again in 10 minutes.") });
      const token = remote.token();
      const b = await readJson(req).catch(() => ({}) as Record<string, unknown>);
      if (!checkLogin(b.token, token)) {
        logins.fail(key);
        return send(res, 401, { error: "bad_token", message: tr("토큰이 맞지 않습니다.", "That token is not right.") });
      }
      logins.clear(key);
      res.setHeader("set-cookie", sessionCookie(req, token!));
      return send(res, 200, { ok: true });
    }
    if (url.pathname === "/api/logout" && req.method === "POST") {
      res.setHeader("set-cookie", clearCookie(req));
      return send(res, 200, { ok: true });
    }
    if (gate(req, url.pathname, rs, remote.token()) !== "ok") return send(res, 401, { error: "unauthorized", message: tr("이 기기에서 쓰려면 접속 토큰으로 로그인하세요.", "Sign in with the access token to use zaevis on this device.") });

    try {
      if (parts[0] !== "api") {
        if (req.method === "GET" && opts.webDir && (await serveStatic(opts.webDir, url.pathname, res))) return;
        if (req.method === "GET" && url.pathname === "/") {
          res.writeHead(404, { "content-type": "text/plain; charset=utf-8" });
          res.end(tr("웹 앱이 아직 빌드되지 않았습니다. 터미널에서 `zaevis run web`을 실행하세요.\n", "The web app is not built yet. Run `zaevis run web` in a terminal.\n"));
          return;
        }
        return notFound(res);
      }

      const route = `${req.method} /${parts.slice(1, 2).join("/")}`;
      const arg = parts[2];

      switch (route) {
        case "GET /health":
          return send(res, 200, { ok: true, worklog: worklog.root, build: process.env.ZAEVIS_BUILD ?? null });

        case "GET /logs":
          if (arg === undefined) return send(res, 200, { months: await worklog.months("log") });
          {
            const entries = await worklog.log(arg);
            return entries === null ? notFound(res) : send(res, 200, { month: arg, entries });
          }

        case "GET /summaries":
          if (arg === undefined) return send(res, 200, { months: await worklog.months("summaries") });
          {
            const markdown = await worklog.summary(arg);
            return markdown === null ? notFound(res) : send(res, 200, { month: arg, markdown });
          }

        case "GET /projects":
          if (arg === undefined) return send(res, 200, { projects: await worklog.projects() });
          {
            const project = await worklog.project(arg);
            return project === null ? notFound(res) : send(res, 200, project);
          }

        case "GET /search": {
          const q = (url.searchParams.get("q") ?? "").trim();
          if (!q) return send(res, 400, { error: "missing_query" });
          const topK = Math.min(Math.max(Number(url.searchParams.get("topK")) || 10, 1), 50);
          return send(res, 200, await search.search(q, topK));
        }

        case "GET /ask": {
          // GET /api/ask → agents, running, last, conversations[]  ·  GET /api/ask/:id → one conversation with its turns
          if (!opts.ask) return notFound(res);
          if (!arg) return send(res, 200, await opts.ask.status());
          const c = safe(() => opts.ask!.conversation(arg)); // a malformed id is just "not found"
          return c ? send(res, 200, c) : notFound(res);
        }

        case "DELETE /ask":
          if (!opts.ask || !arg) return notFound(res);
          return safe(() => opts.ask!.remove(arg)) ? send(res, 200, { ok: true }) : notFound(res);

        case "POST /ask": {
          // POST /api/ask { q, topK?, conversationId?, shown?[{ n, path }], force?: "answer" }
          //   → { answer, sources[{ n, path, label, passage }], agent, ms, conversationId, turn, clarify?, files?[], route{ by, intent } }
          // Every chat line comes here. route.intent "search" (Jev: a lookup) has no answer; "files" hands files over.
          // POST /api/ask/cancel → { cancelled } — the waiting POST /api/ask then answers 409 { error: "cancelled" }
          if (opts.ask && arg === "cancel") return send(res, 200, { cancelled: opts.ask.cancel?.() ?? false });
          if (!opts.ask || arg) return notFound(res);
          const b = await readJson(req);
          const q = typeof b.q === "string" ? b.q.trim() : "";
          if (!q) return send(res, 400, { error: "missing_query", message: tr("질문을 입력하세요.", "Type a question.") });
          const topK = typeof b.topK === "number" && Number.isFinite(b.topK) ? b.topK : undefined;
          const conversationId = typeof b.conversationId === "string" && b.conversationId ? b.conversationId : undefined;
          const shown = Array.isArray(b.shown)
            ? (b.shown as unknown[]).flatMap((x) => {
                const o = x as { n?: unknown; path?: unknown };
                return typeof o?.n === "number" && typeof o.path === "string" ? [{ n: o.n, path: o.path }] : [];
              }).slice(0, 20)
            : undefined;
          const r = await opts.ask.run(q, topK, conversationId, { shown, force: b.force === "answer" ? "answer" : undefined });
          if (!r.ok) return send(res, r.status, { error: r.error, message: r.message, ...(r.rail ? { rail: r.rail } : {}) });
          return send(res, 200, r.result);
        }

        case "GET /knowledge":
          // GET /api/knowledge → { collect, waiting, review[], knowledge, reports, digest } — see knowledge.ts
          if (!opts.knowledge || arg) return notFound(res);
          return send(res, 200, await opts.knowledge());

        case "GET /origins":
          // GET /api/origins?limit= → { files[{ path, source, kind, date, name, bytes }] } newest first
          return send(res, 200, { files: await worklog.origins(Math.min(Math.max(Number(url.searchParams.get("limit")) || 400, 1), 2000)) });

        case "GET /origin": {
          // GET /api/origin?src=<the (src: …) text> → { paths[] } — the files a log line came from
          const src = (url.searchParams.get("src") ?? "").trim();
          if (!src) return send(res, 400, { error: "missing_src" });
          return send(res, 200, { src, paths: await worklog.resolveSource(src) });
        }

        case "GET /file": {
          const rel = (url.searchParams.get("path") ?? "").trim();
          if (!rel) return send(res, 400, { error: "missing_path" });
          // "/obsidian/default/노트.md" is an external datasource source; absolute paths are memory-folder hits.
          const absolute = rel.startsWith("/") || /^[A-Za-z]:[\\/]/.test(rel);
          const indexed = absolute && opts.indexedFile ? opts.indexedFile(rel) : null;
          const f = indexed ?? (rel.startsWith("/") && opts.datasources ? await opts.datasources.file(rel) : await worklog.file(rel));
          return f ? send(res, 200, f) : notFound(res);
        }

        case "POST /transcripts": {
          // POST /api/transcripts/relabel { path } → 202 { file } — speaker labels for a transcript saved without them.
          // Recognizes the kept recording (processed/audio/) again, then rewrites the text as "[A] …" turns. Progress is a
          // job in GET /api/inbox (kind "speakers", file = the transcript's name).
          if (arg !== "relabel") return notFound(res);
          const b = await readJson(req);
          const rel = typeof b.path === "string" ? b.path.trim() : "";
          if (!/^(inbox|processed)\/transcripts\/[^/\\]+\.txt$/.test(rel) || rel.includes("..")) return send(res, 400, { error: "bad_path", message: tr("전사본(.txt)만 화자를 붙일 수 있습니다.", "Only transcripts (.txt) can get speakers.") });
          if (!opts.audio?.relabel) return send(res, 501, { error: "unsupported", message: tr("이 서버는 전사를 하지 않습니다.", "This server does not transcribe.") });
          if (!existsSync(join(worklog.root, rel))) return notFound(res);
          if (!(await audioForTranscript(worklog.root, rel))) return send(res, 404, { error: "no_audio", message: tr("원본 녹음이 processed/audio에 없어 화자를 붙일 수 없습니다.", "The original recording is not in processed/audio, so speakers cannot be added.") });
          const name = rel.split("/").pop()!;
          const busy = (opts.audio.jobs() as Array<{ file?: string; state?: string }>).some((j) => j.file === name && (j.state === "queued" || j.state === "running"));
          if (!busy) opts.audio.relabel(rel);
          return send(res, 202, { file: name });
        }

        case "PUT /transcripts": {
          // PUT /api/transcripts/speakers { path, names: { "A": "재박" } } → { path, speakers[], markdown }
          // Names speakers in a transcript: "[A] " at the start of each turn becomes "[재박] ". Nothing else changes.
          if (arg !== "speakers") return notFound(res);
          const b = await readJson(req);
          const rel = typeof b.path === "string" ? b.path.trim() : "";
          if (!/^(inbox|processed)\/transcripts\/[^/\\]+\.txt$/.test(rel) || rel.includes("..")) return send(res, 400, { error: "bad_path", message: tr("전사본(.txt)만 바꿀 수 있습니다.", "Only transcripts (.txt) can be changed.") });
          const raw = b.names && typeof b.names === "object" ? (b.names as Record<string, unknown>) : {};
          const names: Record<string, string> = {};
          for (const [label, value] of Object.entries(raw)) {
            const name = typeof value === "string" ? cleanSpeakerName(value) : null;
            if (!name) return send(res, 400, { error: "bad_name", message: tr("이름은 한 줄, 20자 이하, 대괄호 없이 적어 주세요.", "Names must be one line, at most 20 characters, without brackets.") });
            names[label] = name;
          }
          const file = join(worklog.root, rel);
          let text: string;
          try {
            text = await readFile(file, "utf8");
          } catch {
            return notFound(res);
          }
          const next = renameSpeakers(text, names);
          if (next !== text) await writeFile(file, next);
          return send(res, 200, { path: rel, speakers: transcriptSpeakers(next), markdown: next });
        }

        case "GET /download": {
          // GET /api/download?path= → the file itself as an attachment (worklog .md/.txt, or an indexed/external original)
          const rel = (url.searchParams.get("path") ?? "").trim();
          if (!rel) return send(res, 400, { error: "missing_path" });
          const absolute = rel.startsWith("/") || /^[A-Za-z]:[\\/]/.test(rel);
          const indexed = absolute && opts.indexedFile ? opts.indexedFile(rel) : null;
          const f = indexed ?? (rel.startsWith("/") && opts.datasources ? await opts.datasources.file(rel) : await worklog.file(rel));
          if (!f) return notFound(res);
          const name = basename(f.path) || "file.txt";
          const body = Buffer.from(f.markdown, "utf8");
          res.writeHead(200, {
            "content-type": `${extname(name).toLowerCase() === ".md" ? "text/markdown" : "text/plain"}; charset=utf-8`,
            "content-length": body.length,
            "content-disposition": contentDisposition(name),
          });
          return void res.end(body);
        }

        case "GET /index":
          return send(res, 200, {
            refreshing: refreshing !== null,
            lastRefresh,
            autorag: await search.status(),
            ...(opts.embedding ? { embedding: await opts.embedding.status() } : {}),
            // `tokenizer`: multilingual (Kiwi morphemes) or whitespace, and whether a rebuild is owed
            ...(opts.tokenizer ? { tokenizer: await opts.tokenizer.sync(refreshing === null) } : {}),
          });

        case "POST /index": {
          const body = await readJson(req);
          // a Kiwi installed since the child started must reach it before this refresh
          if (refreshing === null) await opts.tokenizer?.sync(true);
          startRefresh(body.force === true);
          return send(res, 202, { refreshing: true });
        }

        case "POST /logs": {
          const b = await readJson(req);
          const date = typeof b.date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(b.date) ? new Date(`${b.date}T12:00:00`) : undefined;
          const strs = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
          let added;
          try {
            added = await worklog.appendLog({ text: String(b.text ?? ""), tags: strs(b.tags), projects: strs(b.projects), date });
          } catch (err) {
            throw new HttpError(400, (err as Error).message);
          }
          if (opts.settings?.indexOnInject()) startRefresh(false);
          return send(res, 201, added);
        }

        case "PUT /logs": {
          // PUT /api/logs/:month { raw, text?, tags?, projects?, date? } — edits one line by its current text
          if (!arg) return notFound(res);
          const b = await readJson(req);
          if (typeof b.raw !== "string" || !b.raw.trim()) throw new HttpError(400, tr("raw(현재 줄)가 필요합니다.", "raw (the current line) is required."));
          const strs = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : undefined);
          let r;
          try {
            r = await worklog.updateLog(arg, b.raw, {
              ...(typeof b.text === "string" ? { text: b.text } : {}),
              ...(strs(b.tags) ? { tags: strs(b.tags) } : {}),
              ...(strs(b.projects) ? { projects: strs(b.projects) } : {}),
              ...(typeof b.date === "string" ? { date: b.date } : {}),
            });
          } catch (err) {
            throw new HttpError(400, (err as Error).message);
          }
          if (!r) return send(res, 409, { error: "line_changed", message: tr("그 줄을 찾지 못했습니다. 파일이 바뀌었을 수 있으니 새로고침 뒤 다시 시도하세요.", "That line was not found. The file may have changed; refresh and try again.") });
          if (opts.settings?.indexOnInject()) startRefresh(false);
          return send(res, 200, r);
        }

        case "DELETE /logs": {
          // DELETE /api/logs/:month { raw }
          if (!arg) return notFound(res);
          const b = await readJson(req);
          if (typeof b.raw !== "string" || !b.raw.trim()) throw new HttpError(400, tr("raw(현재 줄)가 필요합니다.", "raw (the current line) is required."));
          if (!(await worklog.deleteLog(arg, b.raw))) return send(res, 409, { error: "line_changed", message: tr("그 줄을 찾지 못했습니다. 새로고침 뒤 다시 시도하세요.", "That line was not found. Refresh and try again.") });
          if (opts.settings?.indexOnInject()) startRefresh(false);
          return send(res, 200, { ok: true });
        }

        case "GET /inbox":
          return send(res, 200, { ...(await worklog.inbox()), jobs: opts.audio?.jobs() ?? [] });

        case "DELETE /inbox": {
          if (arg !== "audio" || !opts.audio?.cancel) return notFound(res);
          const name = url.searchParams.get("name") ?? "";
          if (!name || name !== basename(name)) throw new HttpError(400, tr("파일 이름이 필요합니다.", "A file name is required."));
          if (!opts.audio.cancel(name)) return send(res, 404, { error: "not_running", message: tr("진행 중인 전사가 없습니다.", "No transcription is running.") });
          return send(res, 200, { ok: true, file: name });
        }

        case "POST /inbox": {
          if (arg === "transcripts") {
            const b = await readJson(req, 5 * 1024 * 1024);
            let file;
            try {
              file = await worklog.saveTranscript(String(b.name ?? "memo"), String(b.text ?? ""));
            } catch (err) {
              throw new HttpError(400, (err as Error).message);
            }
            if (opts.settings?.indexOnInject()) startRefresh(false);
            return send(res, 201, { file: basename(file) });
          }
          if (arg === "audio" && opts.audio) {
            const name = url.searchParams.get("name") ?? "";
            const ext = extname(name).toLowerCase();
            if (!AUDIO_EXT.has(ext)) throw new HttpError(400, tr(`지원하지 않는 형식입니다: ${ext || "(확장자 없음)"}`, `Unsupported format: ${ext || "(no extension)"}`));
            const dir = opts.audio.dir();
            await mkdir(dir, { recursive: true });
            const dest = freePath(dir, safeStem(name), ext);
            let size = 0;
            const out = createWriteStream(dest);
            try {
              for await (const chunk of req) {
                size += (chunk as Buffer).length;
                if (size > MAX_AUDIO) throw new HttpError(413, tr("파일이 너무 큽니다 (최대 1GB)", "The file is too large (1 GB max)"));
                if (!out.write(chunk)) await new Promise((r) => out.once("drain", r));
              }
              await new Promise<void>((r, j) => out.end((e?: Error | null) => (e ? j(e) : r())));
            } catch (err) {
              out.destroy();
              await rm(dest, { force: true });
              throw err;
            }
            opts.audio.enqueue(dest);
            return send(res, 202, { file: basename(dest), queued: true });
          }
          return notFound(res);
        }

        case "POST /asr": {
          // POST /api/asr { mode: live|meeting, language?, name? } → { id, mode }
          // POST /api/asr/:id/audio  (body: PCM16) → { events[], partial, text }
          // POST /api/asr/:id/stop → { events[], text, draft? }  (meeting draft under inbox/transcripts/)
          if (!opts.asr) return send(res, 409, { error: "no_asr", message: tr("음성 인식이 없습니다. 설정 → 녹음에서 whisperX를 설치하세요.", "Speech recognition is not installed. Install whisperX in Settings → Recording.") });
          if (!arg) {
            const b = await readJson(req);
            const mode = b.mode === "meeting" ? "meeting" : b.mode === "live" ? "live" : null;
            if (!mode) throw new HttpError(400, tr("mode는 live 또는 meeting 이어야 합니다", "mode must be live or meeting"));
            const language = typeof b.language === "string" && b.language ? b.language : undefined;
            const name = typeof b.name === "string" && b.name.length <= 120 && !/[\\/:*?"<>|\0]/.test(b.name) ? b.name : undefined;
            try {
              return send(res, 201, await opts.asr.create(mode, language, name));
            } catch (err) {
              throw new HttpError(409, (err as Error).message);
            }
          }
          const action = parts[3];
          if (action === "audio") {
            const pcm = await readBuffer(req, MAX_ASR_CHUNK);
            if (pcm.length < 2) throw new HttpError(400, tr("오디오가 비어 있습니다", "The audio is empty"));
            try {
              return send(res, 200, await opts.asr.push(arg, pcm));
            } catch (err) {
              const msg = (err as Error).message;
              if (/세션|없습니다|끝났|session/i.test(msg)) return send(res, 404, { error: "no_session", message: msg });
              throw new HttpError(400, msg);
            }
          }
          if (action === "stop") {
            try {
              return send(res, 200, await opts.asr.stop(arg));
            } catch (err) {
              return send(res, 404, { error: "no_session", message: (err as Error).message });
            }
          }
          return notFound(res);
        }

        case "DELETE /asr": {
          if (!opts.asr || !arg) return notFound(res);
          return send(res, 200, { ok: await opts.asr.cancel(arg) });
        }

        case "POST /voice": {
          // POST /api/voice?name=x.wav  (body: the recording) → { text, ms }
          // Speech typed into the chat: the audio is a temporary file, deleted after reading; nothing is kept.
          if (!opts.voice || arg) return notFound(res);
          const ext = extname(url.searchParams.get("name") ?? "voice.wav").toLowerCase() || ".wav";
          if (!AUDIO_EXT.has(ext)) throw new HttpError(400, tr(`지원하지 않는 형식입니다: ${ext}`, `Unsupported format: ${ext}`));
          const dir = await mkdtemp(join(tmpdir(), "zaevis-voice-"));
          const file = join(dir, `voice${ext}`);
          const started = Date.now();
          let text: string;
          try {
            let size = 0;
            const out = createWriteStream(file);
            try {
              for await (const chunk of req) {
                size += (chunk as Buffer).length;
                if (size > MAX_VOICE) throw new HttpError(413, tr("음성이 너무 깁니다 (최대 약 5분)", "The recording is too long (about 5 minutes max)"));
                if (!out.write(chunk)) await new Promise((r) => out.once("drain", r));
              }
              await new Promise<void>((r, j) => out.end((e?: Error | null) => (e ? j(e) : r())));
            } catch (err) {
              out.destroy();
              throw err;
            }
            if (size < 1000) throw new HttpError(400, tr("녹음된 소리가 없습니다", "Nothing was recorded"));
            text = await opts.voice.transcribe(file);
          } finally {
            // gone before the reply: the recording never outlives the request
            await rm(dir, { recursive: true, force: true });
          }
          return send(res, 200, { text, ms: Date.now() - started });
        }

        case "GET /sources":
          if (!opts.sources) return notFound(res);
          return send(res, 200, { sources: opts.sources.list(), collecting: collecting !== null, progress, lastCollect });

        case "POST /sources": {
          if (!opts.sources) return notFound(res);
          if (arg !== undefined) {
            // POST /api/sources/shell-history/enable-timestamps → { ok, file, changed } (changed=false: the line was already there)
            if (arg === "shell-history" && parts[3] === "enable-timestamps" && opts.sources.enableTimestamps) return send(res, 200, { ok: true, ...(await opts.sources.enableTimestamps()) });
            return notFound(res);
          }
          const b = await readJson(req);
          const name = String(b.name ?? "").trim();
          const command = String(b.command ?? "").trim();
          if (!/^[a-z0-9][a-z0-9_-]{0,39}$/.test(name)) throw new HttpError(400, tr("이름은 영문 소문자·숫자·-·_ 로 40자 이내여야 합니다.", "Names use lowercase letters, digits, - and _, up to 40 characters."));
          if (!command) throw new HttpError(400, tr("실행할 명령이 비어 있습니다.", "The command to run is empty."));
          try {
            opts.sources.add({ name, command, description: typeof b.description === "string" ? b.description : undefined });
          } catch (err) {
            throw new HttpError(409, (err as Error).message);
          }
          return send(res, 201, { ok: true });
        }

        case "PUT /sources": {
          if (!opts.sources || !arg) return notFound(res);
          const b = await readJson(req);
          const patch: Record<string, unknown> = {};
          if (typeof b.enabled === "boolean") patch.enabled = b.enabled;
          if (b.settings && typeof b.settings === "object") Object.assign(patch, b.settings);
          delete patch.name;
          opts.sources.update(arg, patch);
          return send(res, 200, { ok: true });
        }

        case "DELETE /sources":
          if (!opts.sources || !arg) return notFound(res);
          return opts.sources.remove(arg) ? send(res, 200, { ok: true }) : send(res, 400, { error: "builtin", message: tr("기본 데이터소스는 끌 수만 있고 지울 수 없습니다.", "Built-in sources can be turned off but not removed.") });

        // ── external AutoRAG datasources ──────────────────────────────────
        case "GET /datasources":
          // GET /api/datasources → { datasources[], syncing, lastRefresh }
          if (!opts.datasources || arg) return notFound(res);
          return send(res, 200, { datasources: await opts.datasources.list(), syncing: refreshing !== null, lastRefresh });

        case "PUT /datasources": {
          // PUT /api/datasources/:name { enabled?, description?, type?, connector?, channels? } — then syncs the connections
          if (!opts.datasources || !arg) return notFound(res);
          const b = await readJson(req);
          const patch: Record<string, unknown> = {};
          if (typeof b.enabled === "boolean") patch.enabled = b.enabled;
          if (typeof b.description === "string") patch.description = b.description;
          if (typeof b.type === "string" && b.type) patch.type = b.type;
          if (b.connector && typeof b.connector === "object" && !Array.isArray(b.connector)) patch.connector = b.connector;
          if (b.channels && typeof b.channels === "object" && !Array.isArray(b.channels)) patch.channels = b.channels;
          if (b.secrets && typeof b.secrets === "object" && !Array.isArray(b.secrets)) patch.secrets = b.secrets;
          let saved;
          try {
            saved = await opts.datasources.save(arg, patch);
          } catch (err) {
            throw new HttpError(400, (err as Error).message);
          }
          if (saved.enabled && b.sync !== false) startRefresh(false, ["datasources"]);
          return send(res, 200, { ok: true, syncing: refreshing !== null });
        }

        case "DELETE /datasources":
          if (!opts.datasources || !arg) return notFound(res);
          return (await opts.datasources.remove(arg)) ? send(res, 200, { ok: true }) : notFound(res);

        case "POST /datasources": {
          // POST /api/datasources/:name/sync — AutoRAG syncs every enabled connection (there is no per-connection refresh)
          if (!opts.datasources || !arg || parts[3] !== "sync") return notFound(res);
          if (refreshing) return send(res, 409, { error: "busy", message: tr("이미 색인이 진행 중입니다. 끝난 뒤 다시 시도하세요.", "Indexing is already running. Try again when it finishes.") });
          startRefresh(false, ["datasources"]);
          return send(res, 202, { syncing: true });
        }

        case "GET /launch":
          return send(res, 200, { running: launching !== null, launch });

        case "POST /launch":
          // POST /api/launch: the app's splash on a cold start; joins a launch in progress
          startLaunch();
          return send(res, 202, { running: true, launch });

        case "GET /collect":
          return send(res, 200, { collecting: collecting !== null, progress, lastCollect });

        case "GET /hf":
          if (!opts.hf) return notFound(res);
          return send(res, 200, opts.hf.status());

        case "DELETE /hf":
          if (!opts.hf) return notFound(res);
          return send(res, 200, opts.hf.logout());

        case "POST /hf": {
          if (!opts.hf) return notFound(res);
          if (arg === "login") return send(res, 200, await opts.hf.login());
          if (arg === "check") return send(res, 200, await opts.hf.check());
          return notFound(res);
        }

        case "POST /collect": {
          if (!opts.sources) return notFound(res);
          const b = await readJson(req);
          const only = Array.isArray(b.sources) ? b.sources.filter((x): x is string => typeof x === "string") : undefined;
          const withIndex = b.index !== false;
          void startCollect(only, withIndex);
          return send(res, 202, { collecting: true });
        }

        case "GET /settings":
          if (!opts.settings) return notFound(res);
          return send(res, 200, await opts.settings.get());

        // ── reports ─────────────────────────────────────────────────────────
        case "GET /reports": {
          // GET /api/reports → { setting, running, lastRun, reports{daily[],weekly[],monthly[]}, defaults }  ·  GET /api/reports/:kind/:period → the report
          if (!opts.reports) return notFound(res);
          if (!arg) return send(res, 200, await opts.reports.status());
          if (!parts[3]) return notFound(res);
          const r = await opts.reports.read(arg, parts[3]);
          return r ? send(res, 200, r) : notFound(res);
        }

        case "PUT /reports": {
          // PUT /api/reports/settings { daily?: { enabled?, days? }, weekly?: { enabled?, day? }, monthly?: { enabled?, day? } }
          if (!opts.reports || arg !== "settings") return notFound(res);
          const b = await readJson(req);
          try {
            return send(res, 200, await opts.reports.update(b));
          } catch (err) {
            throw new HttpError(400, (err as Error).message);
          }
        }

        case "POST /reports": {
          // POST /api/reports/run { kind, period? } → 202 { started, kind, period, agent } · 409 busy / no_agent · 400 bad kind or period
          if (!opts.reports || arg !== "run") return notFound(res);
          const b = await readJson(req);
          const r = await opts.reports.run(String(b.kind ?? ""), typeof b.period === "string" && b.period ? b.period : undefined);
          return send(res, r.started ? 202 : (r.status ?? 409), r);
        }

        case "GET /digest": {
          if (!opts.digest) return notFound(res);
          if (arg === "proposals") {
            // GET /api/digest/proposals · GET /api/digest/proposals/:id
            const id = parts[3];
            if (!id) return send(res, 200, { proposals: await opts.digest.proposals() });
            const p = await opts.digest.proposal(id);
            return p ? send(res, 200, p) : notFound(res);
          }
          if (arg) return notFound(res);
          return send(res, 200, await opts.digest.status());
        }

        case "PUT /digest": {
          if (!opts.digest) return notFound(res);
          const b = await readJson(req);
          const patch: { subscriptionOnly?: boolean; agent?: string; model?: string; weekly?: boolean; daily?: boolean; review?: boolean; order?: string[]; skip?: string[] } = {};
          if (typeof b.agent === "string") patch.agent = b.agent;
          if (typeof b.model === "string") patch.model = b.model.trim();
          if (typeof b.subscriptionOnly === "boolean") patch.subscriptionOnly = b.subscriptionOnly;
          if (typeof b.weekly === "boolean") patch.weekly = b.weekly;
          if (typeof b.daily === "boolean") patch.daily = b.daily;
          if (typeof b.review === "boolean") patch.review = b.review;
          if (Array.isArray(b.order)) patch.order = b.order.filter((x): x is string => typeof x === "string");
          if (Array.isArray(b.skip)) patch.skip = b.skip.filter((x): x is string => typeof x === "string");
          return send(res, 200, await opts.digest.update(patch));
        }

        case "POST /digest": {
          if (!opts.digest) return notFound(res);
          if (arg === "run") {
            // POST /api/digest/run { scope?: "daily" (default) | "weekly" }
            const b = await readJson(req);
            const { done: _done, ...r } = await opts.digest.run(b.scope === "weekly" ? "weekly" : "daily");
            return send(res, r.started ? 202 : 409, r);
          }
          if (arg === "proposals" && parts[3]) {
            // POST /api/digest/proposals/:id { action: "apply", lines?, projects?, summaries?, processed? } | { action: "dismiss" }
            const b = await readJson(req);
            const r = await opts.digest.act(parts[3], b);
            return r ? send(res, 200, r) : send(res, 409, { error: "not_pending", message: tr("검토할 제안이 없거나 이미 처리됐습니다.", "There is no proposal to review, or it was already handled.") });
          }
          return notFound(res);
        }

        case "POST /settings": {
          // POST /api/settings/rerank/test — checks a key with OpenRouter without saving it
          if (arg !== "rerank" || parts[3] !== "test" || !opts.rerank) return notFound(res);
          const b = await readJson(req);
          return send(res, 200, await opts.rerank.test(typeof b.apiKey === "string" ? b.apiKey : undefined));
        }

        case "PUT /settings": {
          if (arg === "rerank") {
            // PUT /api/settings/rerank { enabled?, model?, apiKey? } — apiKey "" removes the stored key
            if (!opts.rerank) return notFound(res);
            const b = await readJson(req);
            const patch: { enabled?: boolean; model?: string; apiKey?: string } = {};
            if (typeof b.enabled === "boolean") patch.enabled = b.enabled;
            if (typeof b.model === "string") patch.model = b.model.trim();
            if (typeof b.apiKey === "string") patch.apiKey = b.apiKey;
            return send(res, 200, await opts.rerank.update(patch));
          }
          if (arg) return notFound(res);
          if (!opts.settings) return notFound(res);
          const b = await readJson(req);
          const patch: { dailyAt?: string; indexOnInject?: boolean; localEmbedding?: boolean; notifications?: boolean; startAtLogin?: boolean; speakers?: boolean; transcribeSpeed?: "quiet" | "fast"; hotkey?: string; appearance?: Appearance; language?: string; transcribeLanguage?: string; memoryPaths?: string[] } = {};
          if (typeof b.dailyAt === "string") patch.dailyAt = b.dailyAt;
          if (typeof b.indexOnInject === "boolean") patch.indexOnInject = b.indexOnInject;
          if (typeof b.localEmbedding === "boolean") patch.localEmbedding = b.localEmbedding;
          if (typeof b.notifications === "boolean") patch.notifications = b.notifications;
          if (typeof b.startAtLogin === "boolean") patch.startAtLogin = b.startAtLogin;
          if (typeof b.speakers === "boolean") patch.speakers = b.speakers;
          if (b.transcribeSpeed === "quiet" || b.transcribeSpeed === "fast") patch.transcribeSpeed = b.transcribeSpeed;
          if (typeof b.hotkey === "string" && /^[a-z0-9+]{0,60}$/i.test(b.hotkey)) patch.hotkey = b.hotkey; // "meta+shift+space", "" = default
          // { theme: system|light|dark, textScale } — unknown values fall back to the defaults
          if (b.appearance && typeof b.appearance === "object") patch.appearance = normalizeAppearance(b.appearance);
          // language: the user's own ("ko"); transcribeLanguage: "user" | "auto" | a code. Anything else is ignored.
          if (normalizeLanguage(b.language)) patch.language = normalizeLanguage(b.language)!;
          if (b.transcribeLanguage === "user" || b.transcribeLanguage === "auto" || normalizeLanguage(b.transcribeLanguage)) patch.transcribeLanguage = String(b.transcribeLanguage);
          if (Array.isArray(b.memoryPaths)) patch.memoryPaths = b.memoryPaths.filter((x): x is string => typeof x === "string");
          try {
            const out = await opts.settings.update(patch);
            if (patch.localEmbedding !== undefined && opts.embedding) {
              // Existing chunks have no vectors until a full re-index, so rebuild once the daemon is up.
              if (await opts.embedding.set(patch.localEmbedding)) startRefresh(true);
            }
            return send(res, 200, out);
          } catch (err) {
            throw new HttpError(400, (err as Error).message);
          }
        }

        default:
          return notFound(res);
      }
    } catch (err) {
      if (err instanceof HttpError) return send(res, err.status, { error: "bad_request", message: err.message });
      console.error(err);
      return send(res, 500, { error: "internal", message: String((err as Error)?.message ?? err) });
    }
  }
}
