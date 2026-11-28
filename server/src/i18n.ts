// Server-made text in the app's language: error messages, notifications, hints, progress notes.
//
// Every sentence stays next to the code that says it, as `tr("한국어", "English")`, so a reader
// sees both without a key catalog. The language comes from:
//   1. the request: the app sends `Accept-Language` with its screen language (see runWithLocale),
//   2. otherwise `config.appearance.locale` (what the user picked in Settings → 화면 언어),
//   (`ZAEVIS_LOCALE=ko|en` stands in for the setting: tests pin Korean with it)
//   3. "system" → the OS language: Korean if it is Korean, else English (as the app's resolveAppLocale).
// Worklog contents (log headers, collected notes) and agent prompts are data, not UI: they keep
// following `config.language`, not this.

import { AsyncLocalStorage } from "node:async_hooks";
import { readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export type Locale = "ko" | "en";

const store = new AsyncLocalStorage<Locale>();

/** Runs `fn` (and everything it awaits or starts) with `locale` as the current language. */
export function runWithLocale<T>(locale: Locale | null | undefined, fn: () => T): T {
  return locale ? store.run(locale, fn) : fn();
}

/** `Accept-Language: en-US,en;q=0.9` → "en"; nothing usable → null (fall back to the setting). */
export function localeFromHeader(header: string | string[] | undefined): Locale | null {
  const raw = Array.isArray(header) ? header[0] : header;
  if (!raw) return null;
  const ranked = raw
    .split(",")
    .map((part, i) => {
      const [tag, ...params] = part.trim().split(";");
      const q = params.map((p) => p.trim()).find((p) => p.startsWith("q="));
      return { tag: tag.toLowerCase(), q: q ? Number(q.slice(2)) || 0 : 1, i };
    })
    .filter((x) => x.tag && x.q > 0)
    .sort((a, b) => b.q - a.q || a.i - b.i);
  for (const { tag } of ranked) {
    if (tag === "ko" || tag.startsWith("ko-")) return "ko";
    if (tag === "en" || tag.startsWith("en-")) return "en";
  }
  // Any other language: the app shows English for it, so do the same.
  return ranked.length && ranked[0].tag !== "*" ? "en" : null;
}

/** The OS language, as the app decides it: Korean stays Korean, everything else is English. */
export function systemLocale(env: NodeJS.ProcessEnv = process.env): Locale {
  const fromEnv = env.LC_ALL || env.LC_MESSAGES || env.LANG || env.LANGUAGE || "";
  const tag = (fromEnv || Intl.DateTimeFormat().resolvedOptions().locale || "").toLowerCase();
  if (!tag || tag === "c" || tag === "posix" || tag.startsWith("c.")) return "ko"; // headless default: the tool's home language
  return tag.startsWith("ko") ? "ko" : "en";
}

let cached: { file: string; mtime: number; locale: Locale } | null = null;

/** The language the user picked in Settings (`config.appearance.locale`), resolved. */
export function settingLocale(): Locale {
  const file = join(process.env.ZAEVIS_HOME ?? join(homedir(), ".zaevis"), "config.json");
  let mtime = -1;
  try {
    mtime = statSync(file).mtimeMs;
  } catch {}
  if (cached && cached.file === file && cached.mtime === mtime) return cached.locale;
  let picked: unknown;
  try {
    picked = (JSON.parse(readFileSync(file, "utf8")) as { appearance?: { locale?: unknown } }).appearance?.locale;
  } catch {}
  const locale: Locale = picked === "ko" || picked === "en" ? picked : systemLocale();
  cached = { file, mtime, locale };
  return locale;
}

/** The language for text made right now. */
export function currentLocale(): Locale {
  const env = process.env.ZAEVIS_LOCALE;
  return store.getStore() ?? (env === "ko" || env === "en" ? env : settingLocale());
}

/** One sentence in both languages; returns the one for the current language. */
export function tr(ko: string, en: string): string {
  return currentLocale() === "en" ? en : ko;
}

/** A short label from a fixed set: `table` holds the English for each Korean label (unknown ones pass through). */
export function trLabel(ko: string, table: Record<string, string>): string {
  return tr(ko, table[ko] ?? ko);
}

/** Labels for the worklog's kinds of record, shared by search hits (context.ts) and the file catalog (files.ts). */
export const KIND_EN: Record<string, string> = {
  "git 커밋": "git commits",
  "Claude Code 세션": "Claude Code sessions",
  "에이전트 세션": "agent sessions",
  "터미널 명령": "terminal commands",
  "회의 전사본": "meeting transcripts",
  "한 줄 기록": "log lines",
  "프로젝트": "projects",
  "월간 정리": "monthly summary",
  "일간 리포트": "daily report",
  "주간 리포트": "weekly report",
  "전사본": "transcript",
  "전사본 목록": "transcript list",
  "셸 이력": "shell history",
};
