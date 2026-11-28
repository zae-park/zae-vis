// Registry + collector. `collect()` runs the enabled sources and writes
// worklog/sources/<name>/<YYYY-MM-DD>.md, recording per-source status in ~/.zaevis/state.json.

import { existsSync } from "node:fs";
import { appendFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { loadSources, loadState, saveState, type AppConfig, type SourceSettings } from "../config.ts";
import { agentsSource } from "./agents.ts";
import { commandSource, SAFE_NAME } from "./command.ts";
import { gitSource } from "./git.ts";
import { shellHistorySource } from "./shellHistory.ts";
import { transcriptsSource } from "./transcripts.ts";
import { startOfDay, type Source } from "./types.ts";
import { tr } from "../i18n.ts";

// "agent-sessions" replaced the "claude-code" card (2026-10-27); day files it wrote stay under
// worklog/sources/claude-code/ and remain searchable.
export const BUILTIN: Source[] = [gitSource, agentsSource, shellHistorySource, transcriptsSource];

export type SourceInfo = {
  name: string;
  title: string;
  description: string;
  builtin: boolean;
  enabled: boolean;
  settings: Record<string, unknown>;
  options: Source["options"];
  lastRun: string | null;
  lastOk: boolean | null;
  lastError: string | null;
  lastNote: string | null;
};

function resolveSources(cfg: AppConfig): Array<{ source: Source; settings: SourceSettings; builtin: boolean }> {
  const conf = loadSources(cfg);
  const list = BUILTIN.map((source) => ({ source, settings: conf[source.name] ?? { enabled: true }, builtin: true }));
  for (const c of conf.custom ?? []) {
    if (!SAFE_NAME.test(c.name) || BUILTIN.some((b) => b.name === c.name)) continue;
    list.push({ source: commandSource(c.name, c.command, c.description), settings: { enabled: c.enabled !== false, command: c.command }, builtin: false });
  }
  return list;
}

// ── English for the built-in connectors' titles, descriptions and option labels (Korean is the source) ──
const SOURCE_EN: Record<string, string> = {
  "에이전트 세션": "Agent sessions",
  "Claude Code · Codex CLI · Gemini CLI 의 로컬 세션 기록과 ChatGPT 데이터 내보내기에서 요청, 수정한 파일, 실행한 명령을 세션별로 요약합니다. 각 도구는 켜고 끌 수 있고, 기록이 없는 도구는 건너뜁니다.":
    "Summarizes each session's requests, edited files and commands from the local history of Claude Code, Codex CLI and Gemini CLI, and from a ChatGPT data export. Each tool can be turned on or off; tools without history are skipped.",
  "~/.claude/projects 의 세션 — 요청, 고친 파일, 실행한 명령": "Sessions in ~/.claude/projects — requests, edited files, commands",
  "~/.codex/sessions 의 세션 기록 (OpenAI Codex 터미널 에이전트)": "Session history in ~/.codex/sessions (the OpenAI Codex terminal agent)",
  "~/.gemini/tmp 의 대화 기록": "Chat history in ~/.gemini/tmp",
  "ChatGPT 내보내기 폴더 (선택)": "ChatGPT export folder (optional)",
  "ChatGPT 설정 → 데이터 제어 → 데이터 내보내기로 받은 zip을 푼 폴더 (conversations.json이 있는 곳). 비우면 건너뜁니다.":
    "The unzipped folder from ChatGPT Settings → Data controls → Export data (where conversations.json is). Empty skips it.",
  "Claude Code 세션": "Claude Code sessions",
  "~/.claude/projects 의 세션 기록에서 요청, 수정한 파일, 실행한 명령을 세션별로 요약합니다.": "Summarizes each session's requests, edited files and commands from the history in ~/.claude/projects.",
  "세션 기록 폴더": "Session history folder",
  "실행할 명령": "Command to run",
  "git 커밋": "git commits",
  "저장소 상위 폴더 아래 git 저장소의 커밋을 작성자와 함께 모읍니다. macOS가 접근을 묻는 데스크탑·문서·다운로드·사진·음악·보관함에는 들어가지 않습니다.":
    "Collects commits, with their authors, from the git repositories under the parent folder. It does not enter Desktop, Documents, Downloads, Pictures, Music or Library, which macOS asks permission for.",
  "저장소 상위 폴더": "Parent folder of repositories",
  "탐색 깊이": "Search depth",
  "셸 명령 이력": "Shell command history",
  "터미널에서 친 명령(zsh 히스토리)을 모읍니다. 어떤 저장소에서 무엇을 빌드·배포·실행했는지의 흔적이며, cd·ls 같은 잡음과 비밀번호·토큰은 거릅니다. 명령을 친 시각이 없는 줄도 모으며, 그날 수집에 묶습니다. 시각까지 남기려면 zsh에 `setopt EXTENDED_HISTORY`를 켭니다.":
    "Collects the commands you typed in the terminal (zsh history): a trace of what you built, deployed or ran in which repository. Noise like cd and ls, and passwords and tokens, are filtered out. Lines without a time are kept and filed under the day they were collected. To keep times too, turn on `setopt EXTENDED_HISTORY` in zsh.",
  "히스토리 파일": "History file",
  "기본 ~/.zsh_history. bash는 지원하지 않습니다.": "Default ~/.zsh_history. bash is not supported.",
  "회의 전사본": "Meeting transcripts",
  "다른 전사 서비스의 내보내기 폴더에서 전사본을 가져오고, inbox/audio 의 녹음을 whisperX로 전사합니다.": "Imports transcripts from other transcription services' export folders, and transcribes recordings in inbox/audio with whisperX.",
  "가져올 폴더 (전사 서비스 내보내기 경로)": "Folders to import (transcription service export paths)",
  "전사할 녹음 폴더": "Recordings folder to transcribe",
  "whisperX 모델": "whisperX model",
};
const srcText = (s: string): string => tr(s, SOURCE_EN[s] ?? s);

export function listSources(cfg: AppConfig): SourceInfo[] {
  const state = loadState();
  return resolveSources(cfg).map(({ source, settings, builtin }) => {
    const st = state.sources[source.name] ?? {};
    const { enabled, ...rest } = settings;
    return {
      name: source.name,
      title: srcText(source.title),
      description: source.description.startsWith("사용자 커넥터: ") ? tr(source.description, source.description.replace("사용자 커넥터: ", "Custom connector: ")) : srcText(source.description),
      builtin,
      enabled: enabled !== false,
      settings: rest,
      options: source.options?.map((o) => ({ ...o, label: srcText(o.label), ...(o.help !== undefined ? { help: srcText(o.help) } : {}) })),
      lastRun: st.lastRun ?? null,
      lastOk: st.lastOk ?? null,
      lastError: st.lastError ?? null,
      lastNote: st.lastNote ?? null,
    };
  });
}

export type CollectStep = {
  name: string;
  title: string;
  state: "waiting" | "running" | "done" | "failed";
  line?: string;
  /** 0–1 while a transcription phase reports a percent. Null means the phase is running without a number yet. */
  fraction?: number | null;
  note?: string;
  error?: string;
  /** When this step started running. */
  since?: string;
};

/** What the collect screen draws while a run is in progress. `beat` moves even when a step is quiet; `outputAt` moves only when a source prints something. */
export type CollectProgress = {
  startedAt: string;
  beat: string;
  outputAt: string;
  current: { name: string; title: string; line: string; fraction: number | null } | null;
  steps: CollectStep[];
};

export type CollectOptions = { only?: string[]; backfillDays?: number; now?: Date; log?: (m: string) => void; onProgress?: (p: CollectProgress) => void };
export type CollectReport = Array<{ name: string; ok: boolean; days: string[]; note?: string; error?: string }>;

const header = (name: string, day: string) => `# ${name} · ${day}\n\n<!-- zaevis가 자동으로 만든 파일입니다. 직접 고치면 다음 수집 때 덮어씁니다. -->\n\n`;

async function writeDay(dir: string, name: string, day: string, body: string, append: boolean): Promise<void> {
  const file = join(dir, `${day}.md`);
  if (append && existsSync(file)) {
    const existing = await readFile(file, "utf8");
    const fresh = body.split("\n").filter((l) => l.trim() && !existing.includes(l));
    if (fresh.length) await appendFile(file, (existing.endsWith("\n") ? "" : "\n") + fresh.join("\n") + "\n");
    return;
  }
  await writeFile(file, header(name, day) + body.trim() + "\n");
}

export async function collect(cfg: AppConfig, opts: CollectOptions = {}): Promise<CollectReport> {
  const now = opts.now ?? new Date();
  const log = opts.log ?? ((m: string) => console.error(m));
  const state = loadState();
  const report: CollectReport = [];
  const targets = resolveSources(cfg).filter(({ source, settings }) => (opts.only?.length ? opts.only.includes(source.name) : settings.enabled !== false));
  const stamp = () => new Date().toISOString();
  const progress: CollectProgress = {
    startedAt: now.toISOString(),
    beat: now.toISOString(),
    outputAt: now.toISOString(),
    current: null,
    steps: targets.map(({ source }) => ({ name: source.name, title: source.title, state: "waiting" as const })),
  };
  const publish = () => opts.onProgress?.({ ...progress, current: progress.current ? { ...progress.current } : null, steps: progress.steps.map((s) => ({ ...s })) });
  const beat = () => {
    progress.beat = stamp();
    publish();
  };
  const note = (line: string, fraction?: number | null) => {
    progress.beat = progress.outputAt = stamp();
    const next = fraction === undefined ? (progress.current?.fraction ?? null) : fraction;
    if (progress.current) {
      progress.current.line = line;
      progress.current.fraction = next;
    }
    const step = progress.steps.find((s) => s.name === progress.current?.name);
    if (step) {
      step.line = line;
      if (fraction !== undefined) step.fraction = fraction;
    }
    log(line);
    publish();
  };
  publish();

  for (const { source, settings } of targets) {
    const step = progress.steps.find((s) => s.name === source.name)!;
    const st = (state.sources[source.name] ??= {});
    // Re-read from the start of the last run's day so every touched day file is rebuilt whole.
    const last = st.lastRun ? new Date(st.lastRun) : new Date(now.getTime() - (opts.backfillDays ?? 7) * 86_400_000);
    const from = startOfDay(last);
    step.state = "running";
    step.since = stamp();
    step.line = tr(`${source.title} 수집 중`, `Collecting ${srcText(source.title)}`);
    step.fraction = null;
    progress.current = { name: source.name, title: source.title, line: step.line, fraction: null };
    beat();
    try {
      const { days, note: summary } = await source.collect({ from, to: now, settings, config: cfg, log: note, tick: beat });
      const dir = join(cfg.worklogDir, "sources", source.name);
      await mkdir(dir, { recursive: true });
      for (const [day, body] of Object.entries(days)) if (body.trim()) await writeDay(dir, source.name, day, body, source.append === true);
      Object.assign(st, { lastRun: now.toISOString(), lastOk: true, lastError: undefined, lastNote: summary });
      step.state = "done";
      step.note = summary;
      report.push({ name: source.name, ok: true, days: Object.keys(days).sort(), note: summary });
    } catch (err) {
      const msg = (err as Error).message;
      Object.assign(st, { lastOk: false, lastError: msg, lastErrorAt: now.toISOString() });
      step.state = "failed";
      step.error = msg;
      report.push({ name: source.name, ok: false, days: [], error: msg });
    }
    progress.current = null;
    beat();
  }
  saveState(state);
  return report;
}
