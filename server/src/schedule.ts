// Daily collect + index via macOS launchd (a LaunchAgent in ~/Library/LaunchAgents).
// launchd runs a missed StartCalendarInterval job when the Mac wakes; RunAtLoad + `--if-stale`
// covers the case where the Mac was off at the scheduled time.

import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { loadConfig, stateDir } from "./config.ts";
import { tr } from "./i18n.ts";

const run = promisify(execFile);
const BASE_LABEL = "io.github.zaepark.zaevis.daily";
/** A non-default state folder (ZAEVIS_HOME) gets its own launchd job, so a test install never unloads the real one. */
export function labelFor(stateHome: string | undefined, home = homedir()): string {
  if (!stateHome || resolve(stateHome) === join(home, ".zaevis")) return BASE_LABEL;
  const tag = basename(resolve(stateHome)).replace(/[^A-Za-z0-9-]+/g, "-").toLowerCase();
  const hash = createHash("sha1").update(resolve(stateHome)).digest("hex").slice(0, 6);
  return `${BASE_LABEL}.${tag}-${hash}`;
}
export const LABEL = labelFor(process.env.ZAEVIS_HOME);
export const plistPath = (): string => join(homedir(), "Library", "LaunchAgents", `${LABEL}.plist`);
export const zaevisBin = (): string => resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "bin", process.platform === "win32" ? "zaevis.cmd" : "zaevis");

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

export function parseTime(hhmm: string): { hour: number; minute: number } {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm.trim());
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) throw new Error(tr(`시각 형식이 올바르지 않습니다: ${hhmm} (예: 18:30)`, `Bad time: ${hhmm} (e.g. 18:30)`));
  return { hour: Number(m[1]), minute: Number(m[2]) };
}

export function renderPlist(opts: { dailyAt: string; bin: string; path: string; logFile: string; env?: Record<string, string> }): string {
  const { hour, minute } = parseTime(opts.dailyAt);
  const extraEnv = Object.entries(opts.env ?? {})
    .map(([k, v]) => `\n\t\t<key>${esc(k)}</key>\n\t\t<string>${esc(v)}</string>`)
    .join("");
  return `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>${LABEL}</string>
	<key>ProgramArguments</key>
	<array>
		<string>${esc(opts.bin)}</string>
		<string>daily</string>
		<string>--if-stale</string>
	</array>
	<key>EnvironmentVariables</key>
	<dict>
		<key>PATH</key>
		<string>${esc(opts.path)}</string>${extraEnv}
	</dict>
	<key>StartCalendarInterval</key>
	<dict>
		<key>Hour</key>
		<integer>${hour}</integer>
		<key>Minute</key>
		<integer>${minute}</integer>
	</dict>
	<key>RunAtLoad</key>
	<true/>
	<key>StandardOutPath</key>
	<string>${esc(opts.logFile)}</string>
	<key>StandardErrorPath</key>
	<string>${esc(opts.logFile)}</string>
</dict>
</plist>
`;
}

function launchdPath(): string {
  const h = homedir();
  const dirs = [dirname(process.execPath), "/opt/homebrew/bin", "/usr/local/bin", join(h, ".cargo", "bin"), join(h, ".local", "bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin"];
  return [...new Set(dirs)].join(":");
}

const domain = () => `gui/${process.getuid?.() ?? 501}`;

export type ScheduleStatus = {
  supported: boolean;
  installed: boolean;
  loaded: boolean;
  dailyAt: string | null;
  plist: string;
  hint?: string;
  /** Windows: the sign-in entry (HKCU Run) that catches up a missed day, like launchd's RunAtLoad. */
  atLogin?: boolean;
  /** Windows: that entry also starts the server, so search and the web app work without opening the app. */
  startAtLogin?: boolean;
};

const WIN = process.platform === "win32";
/** Windows: the Task Scheduler entry runs this script (env + log redirect can't go in /TR cleanly). */
export const winTaskScript = (): string => join(stateDir(), "daily.cmd");
/** Windows: what we registered (schtasks' query output is localized, so we keep our own record). */
const winRecord = (): string => join(stateDir(), "schedule.json");

/** Windows: what runs at sign-in (the HKCU Run entry starts it through its .vbs). */
export const winLogonScript = (): string => join(stateDir(), "logon.cmd");
/** The Run value name: the task label, so a test state folder gets its own entry too. */
const RUN_KEY = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run";

export function renderWinTask(opts: { bin: string; stateHome?: string; logFile: string; startServer?: boolean }): string {
  const env = opts.stateHome ? `set "ZAEVIS_HOME=${opts.stateHome}"\r\n` : "";
  // `start` first: it returns once the server listens (it runs detached), then the catch-up collect
  const server = opts.startServer ? `"${opts.bin}" start >> "${opts.logFile}" 2>&1\r\n` : "";
  return `@echo off\r\n${env}${server}"${opts.bin}" daily --if-stale >> "${opts.logFile}" 2>&1\r\n`;
}

/**
 * A .vbs that runs `script` with no window. Task Scheduler and the Run key start a .cmd in a
 * console that flashes up on the desktop; `WScript.Shell.Run …, 0` keeps it hidden.
 */
export function renderWinHidden(script: string): string {
  return `CreateObject("WScript.Shell").Run """${script.replace(/"/g, "")}""", 0, False\r\n`;
}

/** The command a task or the Run key starts: the hidden wrapper of `script`. */
export const winHiddenCommand = (vbs: string): string => `wscript.exe //B //Nologo "${vbs}"`;
const vbsFor = (cmd: string): string => cmd.replace(/\.cmd$/i, ".vbs");

export async function scheduleStatus(dailyAtHint = "18:30"): Promise<ScheduleStatus> {
  if (WIN) {
    const plist = winTaskScript();
    const base = { plist, supported: true };
    if (!existsSync(winRecord())) return { ...base, installed: false, loaded: false, dailyAt: null };
    const rec = JSON.parse(await readFile(winRecord(), "utf8")) as { dailyAt?: string; startAtLogin?: boolean };
    const loaded = await run("schtasks", ["/Query", "/TN", LABEL]).then(() => true, () => false);
    const atLogin = await run("reg", ["query", RUN_KEY, "/v", LABEL]).then(() => true, () => false);
    return { ...base, installed: true, loaded, dailyAt: rec.dailyAt ?? null, atLogin, startAtLogin: atLogin && rec.startAtLogin === true };
  }
  const plist = plistPath();
  const base = { plist, supported: process.platform === "darwin" };
  if (!existsSync(plist)) {
    return { ...base, installed: false, loaded: false, dailyAt: null, hint: base.supported ? undefined : cronHint(dailyAtHint) };
  }
  const xml = await readFile(plist, "utf8");
  const h = /<key>Hour<\/key>\s*<integer>(\d+)<\/integer>/.exec(xml)?.[1];
  const m = /<key>Minute<\/key>\s*<integer>(\d+)<\/integer>/.exec(xml)?.[1];
  const dailyAt = h && m ? `${h.padStart(2, "0")}:${m.padStart(2, "0")}` : null;
  let loaded = false;
  if (base.supported) loaded = await run("launchctl", ["print", `${domain()}/${LABEL}`]).then(() => true, () => false);
  return { ...base, installed: true, loaded, dailyAt };
}

export function cronHint(dailyAt: string): string {
  const { hour, minute } = parseTime(dailyAt);
  return tr(`crontab -e 에 추가: `, `Add with crontab -e: `) + `${minute} ${hour} * * * ${zaevisBin()} daily --if-stale`;
}

export async function installSchedule(dailyAt: string, opts: { startAtLogin?: boolean } = {}): Promise<ScheduleStatus> {
  const { hour, minute } = parseTime(dailyAt);
  await mkdir(stateDir(), { recursive: true });
  if (WIN) {
    // Task Scheduler, daily at HH:MM, as the current user, with no console window (the .vbs).
    const startAtLogin = opts.startAtLogin ?? loadConfig().startAtLogin;
    const common = { bin: zaevisBin(), stateHome: process.env.ZAEVIS_HOME, logFile: join(stateDir(), "daily.log") };
    await writeFile(winTaskScript(), renderWinTask(common));
    await writeFile(vbsFor(winTaskScript()), renderWinHidden(winTaskScript()));
    const st = `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
    await run("schtasks", ["/Create", "/F", "/SC", "DAILY", "/TN", LABEL, "/ST", st, "/TR", winHiddenCommand(vbsFor(winTaskScript()))]);
    // Sign-in: a missed 18:30 (the PC was off) is caught up by `daily --if-stale`, as launchd's RunAtLoad
    // does on macOS. The per-user Run key needs no admin rights (a schtasks ONLOGON trigger does).
    await writeFile(winLogonScript(), renderWinTask({ ...common, startServer: startAtLogin }));
    await writeFile(vbsFor(winLogonScript()), renderWinHidden(winLogonScript()));
    await run("reg", ["add", RUN_KEY, "/v", LABEL, "/t", "REG_SZ", "/d", winHiddenCommand(vbsFor(winLogonScript())), "/f"]);
    await writeFile(winRecord(), JSON.stringify({ dailyAt: st, task: LABEL, script: winTaskScript(), logon: winLogonScript(), startAtLogin }, null, 2) + "\n");
    return scheduleStatus();
  }
  if (process.platform !== "darwin") return { supported: false, installed: false, loaded: false, dailyAt, plist: plistPath(), hint: cronHint(dailyAt) };
  await mkdir(dirname(plistPath()), { recursive: true });
  // A custom state folder (ZAEVIS_HOME) must reach the job too, or it would collect into ~/.zaevis.
  const env = process.env.ZAEVIS_HOME ? { ZAEVIS_HOME: process.env.ZAEVIS_HOME } : undefined;
  await writeFile(plistPath(), renderPlist({ dailyAt, bin: zaevisBin(), path: launchdPath(), logFile: join(stateDir(), "daily.log"), env }));
  await run("launchctl", ["bootout", `${domain()}/${LABEL}`]).catch(() => {});
  await run("launchctl", ["bootstrap", domain(), plistPath()]);
  return scheduleStatus();
}

export async function removeSchedule(): Promise<ScheduleStatus> {
  if (WIN) {
    await run("schtasks", ["/Delete", "/F", "/TN", LABEL]).catch(() => {});
    await run("reg", ["delete", RUN_KEY, "/v", LABEL, "/f"]).catch(() => {});
    await rm(winRecord(), { force: true });
    for (const f of [winTaskScript(), winLogonScript()]) {
      await rm(f, { force: true });
      await rm(vbsFor(f), { force: true });
    }
    return scheduleStatus();
  }
  if (process.platform === "darwin") await run("launchctl", ["bootout", `${domain()}/${LABEL}`]).catch(() => {});
  await rm(plistPath(), { force: true });
  return scheduleStatus();
}

/** Run if today's slot has passed and hasn't run yet, or if the last run is more than 36h old. */
export function isStale(lastDaily: Date | null, dailyAt: string, now = new Date()): boolean {
  if (!lastDaily) return true;
  const { hour, minute } = parseTime(dailyAt);
  const slot = new Date(now.getFullYear(), now.getMonth(), now.getDate(), hour, minute);
  if (now >= slot && lastDaily < slot) return true;
  return now.getTime() - lastDaily.getTime() > 36 * 3_600_000;
}
