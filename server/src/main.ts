#!/usr/bin/env node
// Entry point: `node src/main.ts` (Node >= 24 runs TypeScript directly). Normally started by `zaevis`.
//
// Settings: ~/.zaevis/config.json (kit/setup.sh), ~/.zaevis/sources.json (data sources).
// Env overrides: ZAEVIS_HOME, WORKLOG_DIR, AUTORAG_CONFIG, ZAEVIS_PORT, ZAEVIS_WEB_DIR.

import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, join } from "node:path";
import { AskRunner } from "./ask.ts";
import { jevJudge } from "./route.ts";
import { AsrHub, meetingDraftBody, meetingDraftRelPath } from "./asr.ts";
import { VoiceTranscriber } from "./voice.ts";
import { AutoRAGMcp } from "./autorag.ts";
import { createApp, type DigestStart, type DigestStarted } from "./app.ts";
import { addCustomSource, expandHome, loadConfig, loadSources, loadState, removeCustomSource, saveAppSettings, saveSourceSettings, saveState, stateDir, transcribeLanguageFor } from "./config.ts";
import * as datasources from "./datasources.ts";
import { DigestRunner, LAUNCH_RECENT_MINUTES, configuredAgents, digestDays, digestDue, lastDigestDate, lastDigestOk, noAgentReason, pickAgent, type DigestScope } from "./digest.ts";
import { knowledgeStatus } from "./knowledge.ts";
import { acceptMemoryPath, indexRoots, readIndexedFile, syncSearchPaths } from "./indexpaths.ts";
import { agentsInOrder, normalizeAgentOrder, normalizeAgentSkip, plannedRail, DEFAULT_AGENT_ORDER } from "./rail.ts";
import { EmbeddingDaemon } from "./embedding.ts";
import { hfStatus, logoutHf, recheckHfModels, startHfLogin } from "./hf.ts";
import { notify } from "./notify.ts";
import * as rerank from "./rerank.ts";
import { KIND_LABEL, ReportRunner, collectBefore, defaultPeriod, isKind, isValidPeriod, mergeReportsSetting, periodRange, readReport } from "./reports.ts";
import * as review from "./review.ts";
import { installSchedule, scheduleStatus } from "./schedule.ts";
import { collect, listSources } from "./sources/index.ts";
import { enableExtendedHistory } from "./sources/shellHistory.ts";
import { TranscribeQueue, venvPython, whisperxBin } from "./transcribe.ts";
import { diarizerStatus, ensureDiarizer } from "./diarize.ts";
import { TokenizerGate } from "./kiwi.ts";
import { Worklog } from "./worklog.ts";
import { tr } from "./i18n.ts";
import { bindAddress, remoteToken } from "./remote.ts";

let cfg = loadConfig();
if (!existsSync(cfg.worklogDir)) {
  console.error(`worklog folder not found: ${cfg.worklogDir}\nRun 'zaevis setup' first or set WORKLOG_DIR.`);
  process.exit(1);
}
syncSearchPaths(cfg);

// The search child only sees the OpenRouter key while re-ranking is turned on.
// the search child spawns connector CLIs (slacrawl, rclone …) and reads their tokens from env: give it
// the stored secrets and a PATH that covers Homebrew, npm and zaevis's own ext folder
// the Korean tokenizer (Kiwi) lives outside PATH too: the gate hands its paths over and restarts the child when it appears
const search = new AutoRAGMcp({ configPath: cfg.autoragConfig, roots: indexRoots(cfg), env: () => ({ ...datasources.secretsEnv(), ...rerank.childEnv(cfg.rerank), ...tokenizer.env(), PATH: datasources.cliPath() }) });
const tokenizer = new TokenizerGate({ autoragConfig: cfg.autoragConfig, restart: () => search.restart() });
// Keep AutoRAG's config in step with the setting (also clears the lite-init defaults on first start).
rerank.applyToAutoragConfig(cfg.autoragConfig, cfg.rerank, rerank.getKey() !== null);
// Semantic search: a local embedding daemon the server keeps alive (idle-timeout 0) while it runs.
const embedding = new EmbeddingDaemon({ idleTimeout: 0, log: (m) => console.log(m) });
const queue = new TranscribeQueue();
// the chat's microphone: a warm faster-whisper in the whisperX venv, started on the first command
const voice = new VoiceTranscriber({
  python: () => speakerPython(transcriptSettings().whisperxBin as string | undefined),
  model: () => String(transcriptSettings().model ?? "large-v3-turbo"),
  log: (m) => console.log(`[voice] ${m}`),
});
const asr = new AsrHub({
  transcribe: (file, opts) =>
    voice.transcribe(file, opts?.language ?? transcribeLanguageFor(cfg), {
      beamSize: opts?.beamSize,
      vadFilter: opts?.vadFilter,
    }),
});
const digest = new DigestRunner({ notify });

/**
 * "지금 정리하기" (app, chat, CLI): a daily run collects first so today's work is in, then digests every day
 * since the last digest; a weekly run is the Monday one now. New log lines are put into search afterwards.
 */
async function startDigest(scope: DigestScope, how: DigestStart = {}): Promise<DigestStarted> {
  if (how.launch) {
    // opening the app: digest once, unless it is switched off or one just finished (a restart, an update)
    if (!cfg.digest.daily) return { started: false, reason: tr("매일 정리가 꺼져 있습니다.", "Daily digest is turned off.") };
    const last = lastDigestOk();
    if (last && !digestDue(LAUNCH_RECENT_MINUTES / 60)) return { started: false, reason: ((m) => tr(`${m}분 전에 정리했습니다.`, `Digested ${m} min ago.`))(Math.max(1, Math.round((Date.now() - last.getTime()) / 60_000))) };
  }
  const agents = agentsInOrder(cfg.digest, await configuredAgents(cfg.digest));
  const chosen = pickAgent(cfg.digest, agents);
  if (!chosen) return { started: false, reason: noAgentReason(agents) };
  if (digest.status(cfg.digest, cfg.worklogDir).running) return { started: false, reason: tr("이미 정리가 실행 중입니다.", "A digest is already running.") };
  // the launch has just collected: its days; otherwise collect first so today's work is in
  const touched = how.touched;
  const prepare = touched
    ? () => digestDays(cfg.worklogDir, touched)
    : async () => {
        const report = await collect(cfg, { log: (m) => console.log(`[digest] ${m}`) });
        return digestDays(cfg.worklogDir, report.flatMap((r) => r.days));
      };
  const done = digest.run(cfg, cfg.digest, chosen, agents, scope === "daily" ? { scope, prepare } : { scope }).then(async (r) => {
    if (r.changed) await search.refresh(false).catch(() => {});
    return r;
  });
  void done.catch(() => {}); // the HTTP and chat callers do not wait for it
  return { started: true, scope, done };
}
const ask = new AskRunner({ log: (m) => console.log(`[ask] ${m}`) });
const reports = new ReportRunner({ notify, log: (m) => console.log(`[report] ${m}`) });
queue.onDone = (job) => {
  // a finished speaker pass already sent "화자 구분 완료"
  if (job.kind === "speakers") {
    if (job.state !== "done") notify(tr("화자 구분 실패", "Speaker labels failed"), `${job.file}: ${job.error ?? ""}`);
    return;
  }
  notify(job.state === "done" ? tr("전사 완료", "Transcribed") : tr("전사 실패", "Transcription failed"), job.state === "done" ? tr(`${job.result} — inbox에 들어갔습니다.`, `${job.result} — added to the inbox.`) : `${job.file}: ${job.error ?? ""}`);
};
const transcriptSettings = () => loadSources(cfg).transcripts ?? { enabled: true };
/** The whisperX venv's python, where sherpa-onnx goes; null without whisperX. */
const speakerPython = (custom?: string): string | null => {
  const bin = whisperxBin(custom);
  return bin ? venvPython(bin) : null;
};

const server = createApp({
  // config is re-read on settings changes; the listen address needs a restart (`zaevis remote` says so)
  remote: { setting: () => cfg.remote, token: remoteToken },
  worklog: new Worklog(cfg.worklogDir),
  search,
  indexedFile: (path) => readIndexedFile(path, indexRoots(cfg)),
  webDir: cfg.webDir,
  sources: {
    list: () => listSources(cfg),
    collect: (only, hooks) => collect(cfg, { only, log: (m) => console.log(`[collect] ${m}`), onProgress: hooks?.onProgress }),
    update: (name, patch) => saveSourceSettings(name, patch),
    add: (src) => addCustomSource(src),
    remove: (name) => removeCustomSource(name),
    enableTimestamps: () => enableExtendedHistory(),
    recordDaily: ({ ok, index }) => {
      const state = loadState();
      state.daily = { lastRun: new Date().toISOString(), ok, index };
      saveState(state);
    },
  },
  settings: {
    async get() {
      const ts = transcriptSettings();
      return {
        dailyAt: cfg.dailyAt,
        indexOnInject: cfg.indexOnInject,
        worklogDir: cfg.worklogDir,
        memoryPaths: cfg.memoryPaths,
        schedule: await scheduleStatus(cfg.dailyAt),
        lastDaily: loadState().daily ?? null,
        whisperx: whisperxBin(ts.whisperxBin as string | undefined) !== null,
        hf: hfStatus(),
        // `speakers`: the switch, and whether labels can run without an account (sherpa-onnx, diarize.ts)
        transcribeSpeed: cfg.transcribeSpeed,
        speakers: { enabled: cfg.speakers, ...diarizerStatus(speakerPython(ts.whisperxBin as string | undefined)), hfReady: hfStatus().loggedIn && hfStatus().accept.length === 0 },
        localEmbedding: cfg.localEmbedding,
        notifications: cfg.notifications,
        // Windows only: sign-in starts the server (schedule.ts); macOS keeps it with the app
        startAtLogin: { enabled: cfg.startAtLogin, supported: process.platform === "win32" },
        hotkey: cfg.hotkey,
        appearance: cfg.appearance,
        language: cfg.language,
        transcribeLanguage: cfg.transcribeLanguage,
        rerank: rerank.status(cfg.rerank),
        tokenizer: tokenizer.status(),
      };
    },
    async update(patch) {
      if (patch.memoryPaths) {
        const home = homedir();
        patch.memoryPaths = patch.memoryPaths.map((p) => acceptMemoryPath(expandHome(p), cfg.worklogDir, home));
      }
      const before = cfg.memoryPaths.join("\0");
      saveAppSettings(patch);
      cfg = loadConfig();
      if (cfg.memoryPaths.join("\0") !== before) {
        syncSearchPaths(cfg);
        search.setRoots(indexRoots(cfg));
        await search.restart();
        void search.refresh(true).catch(() => {});
      }
      if (patch.speakers === true) {
        // turning it on prepares the package and models now, so the first recording does not wait
        const py = speakerPython(transcriptSettings().whisperxBin as string | undefined);
        if (py) void ensureDiarizer(py, { log: (l) => console.log(`[speakers] ${l}`) });
      }
      if (patch.dailyAt !== undefined || (patch.startAtLogin !== undefined && process.platform === "win32")) {
        const st = await scheduleStatus();
        if (st.supported) await installSchedule(cfg.dailyAt, { startAtLogin: cfg.startAtLogin });
      }
      return this.get();
    },
    indexOnInject: () => cfg.indexOnInject,
  },
  async knowledge() {
    const st = digest.status(cfg.digest, cfg.worklogDir);
    const chosen = pickAgent(cfg.digest, agentsInOrder(cfg.digest, await configuredAgents(cfg.digest)));
    const daily = loadState().daily;
    return knowledgeStatus(cfg.worklogDir, {
      lastDigest: lastDigestDate(cfg.worklogDir),
      proposals: await review.listProposals(),
      collect: daily ? { lastRun: daily.lastRun, ok: daily.ok } : null,
      reports: { daily: cfg.reports.daily.enabled, weekly: cfg.reports.weekly.enabled, monthly: cfg.reports.monthly.enabled },
      digest: { running: st.running, agent: chosen?.id ?? null, weekly: cfg.digest.weekly, daily: cfg.digest.daily, nextWeekly: st.nextWeekly, review: cfg.digest.review },
    });
  },
  digest: {
    async status() {
      const agents = agentsInOrder(cfg.digest, await configuredAgents(cfg.digest));
      const chosen = pickAgent(cfg.digest, agents);
      const st = digest.status(cfg.digest, cfg.worklogDir);
      return { ...st, setting: cfg.digest, agents, chosen: chosen?.id ?? null, rail: st.running && st.rail.length ? st.rail : plannedRail(cfg.digest, agents) };
    },
    async update(patch) {
      const names = ["auto", ...DEFAULT_AGENT_ORDER] as const;
      const agent = names.find((a) => a === patch.agent) ?? cfg.digest.agent;
      const order = patch.order ? normalizeAgentOrder(patch.order) : cfg.digest.order;
      const skip = patch.skip ? normalizeAgentSkip(patch.skip) : cfg.digest.skip;
      saveAppSettings({ digest: { subscriptionOnly: patch.subscriptionOnly ?? cfg.digest.subscriptionOnly, agent, model: patch.model ?? cfg.digest.model, weekly: patch.weekly ?? cfg.digest.weekly, daily: patch.daily ?? cfg.digest.daily, review: patch.review ?? cfg.digest.review, order, skip } });
      cfg = loadConfig();
      return this.status();
    },
    proposals: () => review.listProposals(),
    proposal: (id) => review.loadProposal(id),
    async act(id, body) {
      const p = await review.loadProposal(id);
      if (!p || p.status !== "pending") return null;
      if (body.action === "dismiss") {
        p.status = "dismissed";
        await review.saveProposal(p);
        return { ok: true, status: p.status };
      }
      const nums = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is number => Number.isInteger(x)) : undefined);
      const strs = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : undefined);
      const applied = await review.applyProposal(cfg.worklogDir, p, {
        lines: nums(body.lines),
        projects: strs(body.projects),
        summaries: typeof body.summaries === "boolean" ? body.summaries : undefined,
        processed: typeof body.processed === "boolean" ? body.processed : undefined,
      });
      p.status = "applied";
      p.appliedAt = new Date().toISOString();
      await review.saveProposal(p);
      if (cfg.indexOnInject) void search.refresh(false).catch(() => {});
      notify(tr("정리 적용", "Digest applied"), tr(`로그 ${applied.lines}줄 · 프로젝트 ${applied.projects.length}개가 worklog에 들어갔습니다.`, `${applied.lines} log lines · ${applied.projects.length} projects added to the worklog.`));
      return { ok: true, status: p.status, applied };
    },
    async run(scope = "daily", how) {
      return startDigest(scope, how);
    },
  },
  ask: {
    async status() {
      const agents = agentsInOrder(cfg.digest, await configuredAgents(cfg.digest));
      const chosen = pickAgent(cfg.digest, agents);
      const st = ask.status();
      // router: Jev decides what a chat line wants when an OpenRouter key is saved, else the answering agent does
      return { ...st, agents, chosen: chosen?.id ?? null, router: !cfg.digest.subscriptionOnly && rerank.getKey() ? "jev" : "agent", setting: { agent: cfg.digest.agent, model: cfg.digest.model }, rail: st.running?.rail?.length ? st.running.rail : plannedRail(cfg.digest, agents) };
    },
    async run(q, topK, conversationId, extra) {
      const agents = agentsInOrder(cfg.digest, await configuredAgents(cfg.digest));
      const agent = pickAgent(cfg.digest, agents);
      const key = cfg.digest.subscriptionOnly ? null : rerank.getKey();
      return ask.ask(q, { search, agent, agents, setting: cfg.digest, worklogDir: cfg.worklogDir, topK, conversationId, judge: key ? jevJudge(key) : null, shown: extra?.shown, force: extra?.force, digestNow: () => startDigest("daily") });
    },
    cancel: () => ask.cancel(),
    conversation: (id) => ask.store.get(id),
    remove: (id) => ask.store.remove(id),
  },
  reports: {
    async status() {
      const agents = agentsInOrder(cfg.digest, await configuredAgents(cfg.digest));
      const st = await reports.status(cfg);
      return { ...st, agents, chosen: pickAgent(cfg.digest, agents)?.id ?? null, rail: st.running?.rail?.length ? st.running.rail : plannedRail(cfg.digest, agents) };
    },
    read: async (kind, period) => (isKind(kind) ? readReport(cfg.worklogDir, kind, period) : null),
    async update(patch) {
      saveAppSettings({ reports: mergeReportsSetting(cfg.reports, patch) }); // throws on a bad value → 400
      cfg = loadConfig();
      return reports.status(cfg);
    },
    async run(kind, period) {
      if (!isKind(kind)) return { started: false, status: 400, error: "bad_kind", reason: tr("종류는 daily·weekly·monthly 중 하나입니다.", "Kind must be daily, weekly or monthly.") };
      const p = period ?? defaultPeriod(kind);
      if (!isValidPeriod(kind, p)) return { started: false, status: 400, error: "bad_period", reason: tr(`기간 형식이 올바르지 않습니다: ${p}`, `Bad period: ${p}`) + ` (${kind === "daily" ? "YYYY-MM-DD" : kind === "weekly" ? "YYYY-Www" : "YYYY-MM"})` };
      const agents = agentsInOrder(cfg.digest, await configuredAgents(cfg.digest));
      const chosen = pickAgent(cfg.digest, agents);
      if (!chosen) return { started: false, status: 409, error: "no_agent", reason: noAgentReason(agents) };
      const cur = reports.current;
      if (cur) return { started: false, status: 409, error: "busy", reason: tr(`이미 ${KIND_LABEL[cur.kind]} 리포트 ${cur.period} 를 만드는 중입니다.`, `Already writing the ${cur.kind} report ${cur.period}.`) };
      // records after the last full collect are not in sources/ yet (the report reads those): collect first
      const prepare = collectBefore(periodRange(kind, p).to, loadState().daily?.lastRun)
        ? async () => {
            await collect(cfg, { log: (m) => console.log(`[report] ${m}`) });
            void search.refresh(false).catch(() => {});
          }
        : undefined;
      void reports.run(cfg, chosen, kind, p, agents, { prepare });
      return { started: true, kind, period: p, agent: chosen.id };
    },
  },
  rerank: {
    status: () => rerank.status(cfg.rerank),
    async update(patch) {
      if (patch.apiKey !== undefined) rerank.setKey(patch.apiKey);
      const next = { enabled: patch.enabled ?? cfg.rerank.enabled, model: patch.model || cfg.rerank.model };
      saveAppSettings({ rerank: next });
      cfg = loadConfig();
      rerank.applyToAutoragConfig(cfg.autoragConfig, cfg.rerank, rerank.getKey() !== null);
      await search.restart();
      return rerank.status(cfg.rerank);
    },
    test: (apiKey) => rerank.testKey(apiKey ?? rerank.getKey() ?? ""),
  },
  embedding: {
    status: async () => embedding.health(),
    set: async (enabled) => {
      if (!enabled) {
        await embedding.stop();
        return false;
      }
      const was = embedding.current.state;
      const s = await embedding.start();
      const became = s.state === "ready" && was !== "ready";
      if (became) {
        const state = loadState();
        state.embedding = { model: s.model ?? "", builtAt: new Date().toISOString() };
        saveState(state);
      }
      return became;
    },
  },
  tokenizer: {
    sync: (canRestart) => tokenizer.sync(canRestart),
    refreshed: (force, ok) => tokenizer.refreshed(force, ok),
  },
  hf: {
    status: () => hfStatus(),
    login: () => startHfLogin(),
    check: () => recheckHfModels(),
    logout: () => logoutHf(),
  },
  voice: {
    transcribe: (file) => voice.transcribe(file, transcribeLanguageFor(cfg)),
  },
  asr: {
    create: async (mode, language, name) => {
      if (!speakerPython(transcriptSettings().whisperxBin as string | undefined)) {
        throw new Error(tr("음성으로 말하려면 whisperX가 필요합니다. 설정 → 녹음에서 설치하세요.", "Speaking needs whisperX. Install it in Settings → Recording."));
      }
      const s = await asr.create(mode, language ?? transcribeLanguageFor(cfg), name);
      return { id: s.id, mode: s.mode };
    },
    push: async (id, pcm) => {
      const s = asr.get(id);
      if (!s) throw new Error(tr("세션이 없습니다", "No such session"));
      return s.pushAudio(pcm);
    },
    stop: async (id) => {
      const s = asr.get(id);
      if (!s) throw new Error(tr("세션이 없습니다", "No such session"));
      const out = await s.stop();
      let draft: string | undefined;
      // Meeting: leave a readable draft in inbox so the wait for whisperX is not blank.
      // whisperX overwrites the same stem when the full-file job finishes.
      if (s.mode === "meeting" && out.text.trim()) {
        draft = meetingDraftRelPath(s.name, s.id);
        const stem = basename(draft).replace(/\.md$/, "");
        mkdirSync(join(cfg.worklogDir, "inbox", "transcripts"), { recursive: true });
        writeFileSync(join(cfg.worklogDir, draft), meetingDraftBody(stem, out.text));
      }
      asr.forget(id);
      return { ...out, draft };
    },
    cancel: (id) => asr.remove(id),
  },
  audio: {
    dir: () => String(transcriptSettings().audioDir ?? join(cfg.worklogDir, "inbox", "audio")),
    enqueue: (file) => {
      const ts = transcriptSettings();
      queue.enqueue(file, cfg.worklogDir, { language: transcribeLanguageFor(cfg), model: String(ts.model ?? "large-v3-turbo"), speakers: cfg.speakers, speed: cfg.transcribeSpeed, whisperxBin: ts.whisperxBin as string | undefined });
    },
    relabel: (path) => {
      const ts = transcriptSettings();
      queue.enqueueRelabel(join(cfg.worklogDir, path), cfg.worklogDir, { language: transcribeLanguageFor(cfg), model: String(ts.model ?? "large-v3-turbo"), speed: cfg.transcribeSpeed, whisperxBin: ts.whisperxBin as string | undefined });
    },
    jobs: () => queue.jobs,
    cancel: (file) => queue.cancel(file),
  },
  datasources: {
    list: async () => datasources.listStatus(cfg.autoragConfig, (await search.datasources()) as datasources.AutoragDatasource[] | null, loadState().datasources ?? {}),
    async save(name, patch) {
      const entry = datasources.saveDatasource(cfg.autoragConfig, name, patch as datasources.SavePatch);
      await search.restart(); // the child reads config.json only at start
      return { enabled: entry.enabled !== false };
    },
    async remove(name) {
      const removed = datasources.removeDatasource(cfg.autoragConfig, name);
      if (removed) {
        await search.restart();
        const state = loadState();
        if (state.datasources) delete state.datasources[name];
        saveState(state);
      }
      return removed;
    },
    file: (path) => datasources.readExternalFile(cfg.autoragConfig, path),
    recordSync(result, error) {
      const state = loadState();
      state.datasources = { ...(state.datasources ?? {}), ...datasources.syncRecords(result, error, Object.keys(datasources.readDatasources(cfg.autoragConfig))) };
      saveState(state);
    },
  },
});

const host = bindAddress(cfg.remote);
server.listen(cfg.port, host, () => {
  // Windows launches us via `cmd /c start`, so the parent never sees our pid — write it here.
  try {
    writeFileSync(join(stateDir(), "server.pid"), String(process.pid));
  } catch {}
  console.log(`zaevis server  http://${host}:${cfg.port}`);
  if (cfg.remote.enabled) {
    console.log(`  remote  : on — hosts ${cfg.remote.hosts.join(", ") || "(none listed)"}, bind ${cfg.remote.bind}${remoteToken() ? "" : " — NO TOKEN: run 'zaevis remote token'"}`);
    if (cfg.remote.bind === "all") console.log("  remote  : listening on every interface over plain http — prefer a tunnel with HTTPS (docs/remote.md)");
  }
  console.log(`  worklog : ${cfg.worklogDir}`);
  console.log(`  autorag : ${cfg.autoragConfig}`);
  console.log(`  web app : ${existsSync(join(cfg.webDir, "index.html")) ? cfg.webDir : "(not built — run: zaevis run web)"}`);
  if (cfg.localEmbedding) void startEmbeddingAtBoot();
});

/** Starts the daemon; the first time a model is available, rebuilds the index so existing chunks get vectors. */
async function startEmbeddingAtBoot(): Promise<void> {
  const s = await embedding.start();
  if (s.state !== "ready") {
    if (s.state === "failed") console.error(`[embedding] ${s.error}`);
    return;
  }
  const state = loadState();
  if (state.embedding?.model === s.model) return;
  console.log(`[embedding] first run with ${s.model}: rebuilding the index so every chunk gets a vector`);
  try {
    const res = await fetch(`http://127.0.0.1:${cfg.port}/api/index`, {
      method: "POST",
      headers: { "content-type": "application/json", "x-zaevis": "1" },
      body: JSON.stringify({ force: true }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.embedding = { model: s.model ?? "", builtAt: new Date().toISOString() };
    saveState(state);
  } catch (err) {
    console.error(`[embedding] rebuild request failed: ${(err as Error).message}`);
  }
}

const shutdown = async () => {
  server.close();
  await embedding.stop();
  await search.close();
  process.exit(0);
};
process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
