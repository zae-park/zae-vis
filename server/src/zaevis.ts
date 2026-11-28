#!/usr/bin/env node
// The `zaevis` command, one implementation for macOS, Windows and Linux. `bin/zaevis` (sh) and
// `bin/zaevis.cmd` only find a Node and run this file. The app bundle runs it the same way.
//
//   node src/zaevis.ts <command> [args…]      see usage() below

import { spawn, spawnSync } from "node:child_process";
import { appendFileSync, closeSync, existsSync, mkdirSync, openSync, readFileSync, readSync, readdirSync, statSync, symlinkSync, unlinkSync, watchFile, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, delimiter, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { loadConfig, stateDir } from "./config.ts";
import { scheduleStatus } from "./schedule.ts";
import { exec, parseSetupArgs, runSetup, which } from "./setup.ts";
import { extBinDir, extNpmBinDir, findBin, installPlan } from "./datasources.ts";
import { KIWI_VERSION, installKiwi, probeKiwi } from "./kiwi.ts";
import { diarizeDir, installDiarizer } from "./diarize.ts";
import { tr } from "./i18n.ts";

const WIN = process.platform === "win32";
const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SERVER = join(ROOT, "server");
const APP = join(ROOT, "app");
const STATE = stateDir();
const PID_FILE = join(STATE, "server.pid");
const LOG_FILE = join(STATE, "server.log");
/** Inside the app bundle: the Node runtime, MinSync and the web build travel with us. */
const BUNDLED = existsSync(join(ROOT, "node", WIN ? "node.exe" : join("bin", "node")));
const BUILD = BUNDLED && existsSync(join(ROOT, "VERSION")) ? readFileSync(join(ROOT, "VERSION"), "utf8").trim() : "";

if (BUNDLED) {
  process.env.PATH = [join(ROOT, "node", WIN ? "" : "bin"), join(ROOT, "bin"), process.env.PATH ?? ""].join(delimiter);
  process.env.ZAEVIS_WEB_DIR ??= join(ROOT, "web");
  if (BUILD) process.env.ZAEVIS_BUILD = BUILD;
}

const tty = process.stdout.isTTY && !process.env.NO_COLOR;
const paint = (code: string) => (s: string) => (tty ? `\x1b[${code}m${s}\x1b[0m` : s);
const B = paint("1"), D = paint("2"), R = paint("31"), G = paint("32"), Y = paint("33");
const say = (s: string) => console.log(s);
const info = (s: string) => console.log(`${D("›")} ${s}`);
const warn = (s: string) => console.error(`${Y("!")} ${s}`);
const die = (s: string): never => {
  console.error(`${R("✗")} ${s}`);
  process.exit(1);
};

function usage(): void {
  say(`${B("zaevis")} — 작업 기록 · 지식 관리

${B("실행")}
  zaevis run cli              터미널에서 검색·로그 보기 (대화형)
  zaevis run web [--rebuild]  브라우저로 열기 (필요하면 웹 앱을 빌드)
  zaevis run app [--release]  데스크톱 앱 실행 (기본: flutter 개발 모드, --release: 빌드 후 실행)
  zaevis run server           API 서버를 이 터미널에서 실행 (foreground)

${B("바로 쓰기")}
  zaevis search <검색어>      검색           zaevis log [YYYY-MM]     월별 로그
  zaevis ask "<질문>"         기록을 근거로 답 — 설치된 에이전트 CLI(Claude Code·Codex·Gemini)나 OpenRouter 키로, 출처 [n] 포함
  zaevis projects             프로젝트 목록  zaevis summary [YYYY-MM] 월간 정리
  zaevis index [--refresh]    색인 상태 / 갱신 (--force: 처음부터)
  zaevis digest [--run [--weekly]]  정리(지식화) 상태 / 지금 수집하고 로그로 정리(--weekly: 프로젝트 갱신) — 설치된 에이전트(Claude Code·Codex·Gemini) 또는 OpenRouter 키로

${B("기록 넣기 (실시간)")}
  zaevis add "#decision [[프로젝트]] 무엇을, 왜"   한 줄 기록
  zaevis ingest <파일…>       전사본(.txt .md .vtt .srt)은 inbox로, 녹음은 whisperX로 바로 전사
  zaevis redact [--apply]     worklog에 남은 비밀(토큰·비밀번호) 찾기, --apply면 가림
  zaevis inbox                inbox와 전사 작업 보기

${B("수집 (배치)")}
  zaevis collect [이름…]      지금 수집하고 색인 (--no-index: 색인 생략)
  zaevis sources [on|off 이름]  데이터소스 상태 / 켜기·끄기
  zaevis schedule [install [HH:MM]|remove]   매일 수집·색인 예약 (macOS launchd · Windows 작업 스케줄러)
  zaevis daily [--if-stale]   예약이 실행하는 명령 (수집 + 색인)

${B("관리")}
  zaevis install              'zaevis' 명령을 PATH에 등록
  zaevis setup [옵션]         worklog 폴더·AutoRAG·예약 초기 설정
  zaevis build web|app        앱 빌드만
  zaevis start | stop | status | logs   백그라운드 서버 관리
  zaevis ext install whisperx  녹음 전사 확장 설치 (<상태 폴더>/ext/whisperx)
  zaevis ext install diarize   화자 구분 모델 (whisperX 설치에 포함, 계정 없이 sherpa-onnx, 약 33MB)
  zaevis ext install kiwi      한국어 형태소 분석기 설치 — 활용형(인증서를)도 키워드 검색 (<상태 폴더>/ext/kiwi, 약 130MB)
  zaevis ext install <cli>     외부 소스 CLI 설치 (slacrawl·notcrawl·mailcrawl… → <상태 폴더>/ext/npm, rclone·hister → brew)
  zaevis remote [on|off|token|host add <이름>]  다른 기기의 브라우저에서 쓰기 (토큰 로그인, docs/remote.md)
  zaevis doctor               필요한 도구 점검`);
}

// ── helpers ────────────────────────────────────────────────────────────────

const port = (): number => loadConfig().port;
const url = (): string => `http://127.0.0.1:${port()}`;

async function health(): Promise<{ ok: boolean; build?: string } | null> {
  try {
    const res = await fetch(`${url()}/api/health`, { signal: AbortSignal.timeout(2000) });
    if (!res.ok) return null;
    return (await res.json()) as { ok: boolean; build?: string };
  } catch {
    return null;
  }
}

function pidAlive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

function readPid(): number | null {
  try {
    const n = Number(readFileSync(PID_FILE, "utf8").trim());
    return Number.isInteger(n) && n > 0 ? n : null;
  } catch {
    return null;
  }
}

function killPid(pid: number): void {
  if (WIN) spawnSync("taskkill", ["/PID", String(pid), "/T", "/F"], { stdio: "ignore" });
  else process.kill(pid, "SIGTERM");
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function needNode(): void {
  const major = Number(process.versions.node.split(".")[0]);
  if (major < 24) die(`Node.js 24 이상이 필요합니다 (현재 ${process.version}): https://nodejs.org`);
  if (!existsSync(join(SERVER, "node_modules"))) {
    if (BUNDLED) die(tr(`앱 파일이 손상되었습니다 (${join(SERVER, "node_modules")} 없음). zaevis를 다시 설치하세요.`, `The app files are damaged (${join(SERVER, "node_modules")} is missing). Reinstall zaevis.`));
    info(tr("서버 의존성 설치 중…", "Installing server dependencies…"));
    spawnSync(WIN ? "npm.cmd" : "npm", ["install", "--no-fund", "--no-audit", "--silent"], { cwd: SERVER, stdio: "inherit", shell: WIN });
  }
}

function needFlutter(): string {
  if (BUNDLED) die("앱 설치본에서는 빌드하지 않습니다. 앱을 쓰려면 'zaevis run app'.");
  return which("flutter") ?? die("Flutter가 필요합니다: https://docs.flutter.dev/get-started/install");
}

function hostDevice(): string {
  return WIN ? "windows" : process.platform === "darwin" ? "macos" : "linux";
}

function openUrl(target: string): void {
  if (process.platform === "darwin") spawn("open", [target], { stdio: "ignore", detached: true }).unref();
  else if (WIN) spawn("cmd", ["/c", "start", "", target], { stdio: "ignore", detached: true, windowsHide: true }).unref();
  else if (which("xdg-open")) spawn("xdg-open", [target], { stdio: "ignore", detached: true }).unref();
  else say(`브라우저에서 여세요: ${target}`);
}

/** Runs another src/*.ts entry with this Node, inheriting the terminal. Resolves with its exit code. */
function child(script: string, args: string[], extraEnv: NodeJS.ProcessEnv = {}): Promise<number> {
  return new Promise((res) => {
    const c = spawn(process.execPath, [join(SERVER, "src", script), ...args], { stdio: "inherit", cwd: SERVER, env: { ...process.env, ...extraEnv } });
    c.on("exit", (code) => res(code ?? 1));
    c.on("error", () => res(1));
  });
}

// ── server lifecycle ───────────────────────────────────────────────────────

/** Starts main.ts so it outlives this process. On Windows a plain spawn dies with us
 *  (and Flutter/Dart's Job Object would kill it even with Node's `detached`), so we
 *  launch via `cmd /c start` — a grandchild outside the job. */
function spawnServer(): void {
  const script = join(SERVER, "src", "main.ts");
  // The app passes its screen language for the output it shows; the long-lived server instead
  // follows the saved setting (and each request's Accept-Language), so a later change applies.
  const env = { ...process.env };
  delete env.ZAEVIS_LOCALE;
  try {
    unlinkSync(PID_FILE);
  } catch {}
  if (WIN) {
    const q = (s: string) => `"${s.replace(/"/g, "")}"`;
    const launcher = join(STATE, "server-launch.cmd");
    writeFileSync(launcher, ["@echo off", `cd /d ${q(SERVER)}`, `${q(process.execPath)} ${q(script)} >> ${q(LOG_FILE)} 2>&1`, ""].join("\r\n"));
    spawn("cmd.exe", ["/c", "start", "/b", "", launcher], { cwd: STATE, env, stdio: "ignore", detached: true, windowsHide: true }).unref();
    return;
  }
  const log = openSync(LOG_FILE, "a");
  const proc = spawn(process.execPath, [script], { cwd: SERVER, detached: true, stdio: ["ignore", log, log], env });
  closeSync(log);
  proc.unref();
  if (proc.pid) writeFileSync(PID_FILE, String(proc.pid));
}

async function serverStart(): Promise<void> {
  const h = await health();
  if (h) {
    // the app was replaced while an older build's server kept running
    const stale = BUILD !== "" && (h.build ?? "") !== BUILD;
    const pid = readPid();
    if (!(stale && pid && pidAlive(pid))) return;
    info(tr("이전 빌드의 서버가 떠 있어 다시 시작합니다", "A server from an older build is running; restarting it"));
    killPid(pid);
    try {
      unlinkSync(PID_FILE);
    } catch {}
    for (let i = 0; i < 20 && (await health()); i++) await sleep(250);
  }
  needNode();
  mkdirSync(STATE, { recursive: true });
  info(tr(`서버 시작 (${url()})`, `Starting the server (${url()})`));
  spawnServer();
  for (let i = 0; i < 40; i++) {
    if (await health()) return;
    const pid = readPid();
    // main.ts writes the pid once it listens; if it appeared and then died, fail early
    if (pid && !pidAlive(pid)) {
      console.error(tail(LOG_FILE, 20));
      die(tr(`서버가 시작되지 않았습니다. 처음이라면 'zaevis setup'을 먼저 실행하세요. (로그: ${LOG_FILE})`, `The server did not start. If this is the first run, run 'zaevis setup' first. (log: ${LOG_FILE})`));
    }
    await sleep(250);
  }
  die(tr(`서버 응답이 없습니다 (로그: ${LOG_FILE})`, `The server does not answer (log: ${LOG_FILE})`));
}

async function serverStop(): Promise<void> {
  const pid = readPid();
  if (pid && pidAlive(pid)) {
    killPid(pid);
    try {
      unlinkSync(PID_FILE);
    } catch {}
    say(`${G("●")} 서버를 멈췄습니다.`);
  } else if (await health()) {
    warn(`zaevis가 띄우지 않은 서버가 ${url()}에서 돌고 있습니다. 직접 종료하세요.`);
  } else {
    say("실행 중인 서버가 없습니다.");
  }
}

async function serverStatus(): Promise<void> {
  say((await health()) ? `${G("●")} 서버 실행 중: ${url()}` : `${D("○")} 서버 꺼짐 (${url()})`);
}

function tail(file: string, n: number): string {
  try {
    return readFileSync(file, "utf8").trimEnd().split("\n").slice(-n).join("\n");
  } catch {
    return "";
  }
}

function logsFollow(): void {
  mkdirSync(STATE, { recursive: true });
  if (!existsSync(LOG_FILE)) writeFileSync(LOG_FILE, "");
  say(tail(LOG_FILE, 50));
  let size = statSync(LOG_FILE).size;
  watchFile(LOG_FILE, { interval: 500 }, (cur) => {
    if (cur.size <= size) {
      size = cur.size;
      return;
    }
    const fd = openSync(LOG_FILE, "r");
    const buf = Buffer.alloc(cur.size - size);
    readSyncAll(fd, buf, size);
    closeSync(fd);
    size = cur.size;
    process.stdout.write(buf.toString());
  });
}
function readSyncAll(fd: number, buf: Buffer, pos: number): void {
  let off = 0;
  while (off < buf.length) {
    const n = readSync(fd, buf, off, buf.length - off, pos + off);
    if (n <= 0) break;
    off += n;
  }
}

// ── flutter (development checkout only) ───────────────────────────────────

function ensurePlatform(p: string): void {
  if (existsSync(join(APP, p))) return;
  info(`${p} 플랫폼 폴더 생성`);
  spawnSync(WIN ? "bash" : "bash", [join(APP, "tool", "setup_platforms.sh"), p], { stdio: "inherit", cwd: APP });
}

function webStale(): boolean {
  const index = join(APP, "build", "web", "index.html");
  if (!existsSync(index)) return true;
  const t = statSync(index).mtimeMs;
  const newer = (dir: string): boolean => {
    for (const e of readdirSafe(dir)) {
      const p = join(dir, e);
      const s = statSync(p);
      if (s.isDirectory() ? newer(p) : s.mtimeMs > t) return true;
    }
    return false;
  };
  return newer(join(APP, "lib")) || statSync(join(APP, "pubspec.yaml")).mtimeMs > t;
}
function readdirSafe(dir: string): string[] {
  try {
    return readdirSync(dir);
  } catch {
    return [];
  }
}

async function buildWeb(): Promise<void> {
  const flutter = needFlutter();
  ensurePlatform("web");
  info("웹 앱 빌드 중…");
  await exec(flutter, ["build", "web", "--release"], { cwd: APP });
}

async function buildApp(): Promise<void> {
  const flutter = needFlutter();
  const dev = hostDevice();
  ensurePlatform(dev);
  info(`${dev} 앱 빌드 중…`);
  await exec(flutter, ["build", dev, "--release"], { cwd: APP });
}

function openBuiltApp(): void {
  const dev = hostDevice();
  if (dev === "macos") spawn("open", [join(APP, "build", "macos", "Build", "Products", "Release", "zaevis.app")], { stdio: "ignore" }).unref();
  else if (dev === "windows") spawn(join(APP, "build", "windows", "x64", "runner", "Release", "zaevis.exe"), [], { stdio: "ignore", detached: true }).unref();
  else {
    const bundle = join(APP, "build", "linux");
    for (const arch of readdirSafe(bundle)) spawn(join(bundle, arch, "release", "bundle", "zaevis"), [], { stdio: "ignore", detached: true }).unref();
  }
}

function appBundle(): string | null {
  let p = ROOT;
  while (p !== dirname(p)) {
    if (p.endsWith(".app")) return p;
    p = dirname(p);
  }
  return null;
}

// ── install / ext / doctor ─────────────────────────────────────────────────

function cmdInstall(): void {
  if (WIN) {
    const binDir = process.env.ZAEVIS_BIN_DIR ?? join(process.env.LOCALAPPDATA ?? join(homedir(), "AppData", "Local"), "zaevis", "bin");
    mkdirSync(binDir, { recursive: true });
    writeFileSync(join(binDir, "zaevis.cmd"), `@echo off\r\n"${join(ROOT, "bin", "zaevis.cmd")}" %*\r\n`);
    say(`${G("✓")} ${join(binDir, "zaevis.cmd")}`);
    const cur = spawnSync("powershell", ["-NoProfile", "-Command", "[Environment]::GetEnvironmentVariable('Path','User')"], { encoding: "utf8" }).stdout?.trim() ?? "";
    if (!cur.split(";").includes(binDir)) {
      spawnSync("powershell", ["-NoProfile", "-Command", `[Environment]::SetEnvironmentVariable('Path', [Environment]::GetEnvironmentVariable('Path','User') + ';${binDir}', 'User')`], { stdio: "inherit" });
      say(`${G("✓")} 사용자 PATH에 추가했습니다. 새 터미널을 열어 'zaevis'를 쓰세요.`);
    } else say("이제 어디서든 'zaevis'를 쓸 수 있습니다.");
    return;
  }
  const binDir = process.env.ZAEVIS_BIN_DIR ?? join(homedir(), ".local", "bin");
  mkdirSync(binDir, { recursive: true });
  const link = join(binDir, "zaevis");
  try {
    unlinkSync(link);
  } catch {}
  symlinkSync(join(ROOT, "bin", "zaevis"), link);
  say(`${G("✓")} ${link} → ${join(ROOT, "bin", "zaevis")}`);
  if ((process.env.PATH ?? "").split(delimiter).includes(binDir)) {
    say("이제 어디서든 'zaevis'를 쓸 수 있습니다.");
    return;
  }
  const rc = (process.env.SHELL ?? "").endsWith("bash") ? join(homedir(), ".bashrc") : join(homedir(), ".zshrc");
  const cur = existsSync(rc) ? readFileSync(rc, "utf8") : "";
  if (!cur.includes("# zaevis")) {
    appendFileSync(rc, `\nexport PATH="${binDir}:$PATH"  # zaevis\n`);
    say(`${G("✓")} ${rc} 에 PATH를 추가했습니다.`);
  }
  say(`새 터미널을 열거나 'source ${rc}' 후 'zaevis'를 쓰세요.`);
}

async function extInstallWhisperx(): Promise<void> {
  // Needs nothing preinstalled: uv fetches Python 3.12, imageio-ffmpeg ships an ffmpeg binary.
  const venv = join(STATE, "ext", "whisperx");
  let uv = which("uv");
  if (!uv) {
    uv = join(STATE, "ext", "uv", WIN ? "uv.exe" : "uv");
    if (!existsSync(uv)) {
      info(tr("uv 내려받는 중 (Python 설치 도구)", "Downloading uv (the Python installer)"));
      mkdirSync(dirname(uv), { recursive: true });
      if (WIN) await exec("powershell", ["-NoProfile", "-ExecutionPolicy", "ByPass", "-Command", `$env:UV_UNMANAGED_INSTALL='${dirname(uv)}'; irm https://astral.sh/uv/install.ps1 | iex`]);
      else await exec("sh", ["-c", `curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="${dirname(uv)}" sh`]);
    }
  }
  info(tr(`whisperX 설치 중 → ${venv} (수 분, 1~2GB)`, `Installing whisperX → ${venv} (a few minutes, 1–2 GB)`));
  await exec(uv, ["venv", "--allow-existing", "--python", "3.12", venv]);
  const py = WIN ? join(venv, "Scripts", "python.exe") : join(venv, "bin", "python");
  await exec(uv, ["pip", "install", "--python", py, "whisperx", "imageio-ffmpeg"]);
  const ff = spawnSync(py, ["-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], { encoding: "utf8" }).stdout.trim();
  const link = WIN ? join(venv, "Scripts", "ffmpeg.exe") : join(venv, "bin", "ffmpeg");
  try {
    unlinkSync(link);
  } catch {}
  if (WIN) writeFileSync(link, readFileSync(ff));
  else symlinkSync(ff, link);
  say(`${G("✓")} ${tr("whisperX 설치 완료. 앱에서 녹음을 올리거나 'zaevis ingest 녹음.m4a'.", "whisperX installed. Upload a recording in the app, or run 'zaevis ingest recording.m4a'.")}`);
  try {
    await installDiarizer({ python: py, uv, log: info });
    say(`${G("✓")} ${tr("화자 구분 준비 완료 (계정 없이, sherpa-onnx)", "Speaker labels ready (no account, sherpa-onnx)")}`);
  } catch (err) {
    say(`${D("○")} ${tr("화자 구분은 첫 녹음 때 다시 준비합니다", "Speaker labels will be prepared again on the first recording")}: ${(err as Error).message}`);
  }
}

/** sherpa-onnx + the two speaker models into the whisperX venv / ext/diarize (see diarize.ts). */
async function extInstallDiarize(): Promise<void> {
  const venv = join(STATE, "ext", "whisperx");
  const py = WIN ? join(venv, "Scripts", "python.exe") : join(venv, "bin", "python");
  if (!existsSync(py)) die(tr("whisperX가 없습니다. 먼저 'zaevis ext install whisperx'를 실행하세요.", "whisperX is missing. Run 'zaevis ext install whisperx' first."));
  await installDiarizer({ python: py, log: info });
  say(`${G("✓")} ${tr("화자 구분 준비 완료", "Speaker labels ready")} → ${diarizeDir()}`);
}

/** Installs the Kiwi library + model for MinSync's Korean BM25 tokenizer (see kiwi.ts). `--force` re-downloads. */
async function extInstallKiwi(force: boolean): Promise<void> {
  const before = probeKiwi();
  if (before.installed && before.source !== "zaevis" && !force) {
    say(`${G("✓")} ${tr("Kiwi 이미 있음", "Kiwi already present")} (${before.source === "env" ? "KIWI_LIBRARY_PATH·KIWI_MODEL_PATH" : before.library})`);
    return;
  }
  const s = await installKiwi({ force, log: info });
  if (!s.installed) die(tr(`설치했지만 찾지 못했습니다: ${s.dir}`, `Installed but not found: ${s.dir}`));
  say(`${G("✓")} ${tr(`Kiwi ${KIWI_VERSION} 설치 완료`, `Kiwi ${KIWI_VERSION} installed`)} → ${s.dir}`);
  say(tr("  검색 색인을 처음부터 다시 만들어야 활용형(인증서를 → 인증서)이 검색됩니다: 앱의 색인 창 → '처음부터 다시', 또는 zaevis index --force", "  Rebuild the search index from scratch so inflected Korean words are found: the app's index window → 'Rebuild from scratch', or zaevis index --force"));
}

/** Installs an external datasource CLI (see datasources.ts TEMPLATES): npm into $STATE/ext/npm, or brew. */
async function extInstallCli(bin: string): Promise<void> {
  const already = findBin(bin);
  if (already) {
    say(`${G("✓")} ${tr(`${bin} 이미 설치됨`, `${bin} already installed`)}: ${already}`);
    return;
  }
  const plan = installPlan(bin);
  if (plan.kind === "none") die(plan.reason);
  if (plan.kind === "npm") {
    mkdirSync(plan.prefix, { recursive: true });
    info(tr(`${bin} 설치 중`, `Installing ${bin}`) + ` (npm → ${plan.prefix})`);
    await exec(plan.npm, ["install", "-g", "--prefix", plan.prefix, "--no-fund", "--no-audit", plan.pkg], { env: { ...process.env, PATH: `${dirname(plan.npm)}${delimiter}${process.env.PATH ?? ""}` } });
  } else if (plan.kind === "brew") {
    info(tr(`${bin} 설치 중`, `Installing ${bin}`) + ` (brew install ${plan.pkg})`);
    await exec(plan.brew, ["install", plan.pkg], { env: { ...process.env, HOMEBREW_NO_AUTO_UPDATE: "1" } });
    if (bin === "hister") await exec(plan.brew, ["services", "start", "hister"]).catch(() => say(D(tr("brew services start hister 는 직접 실행하세요", "Run brew services start hister yourself"))));
  } else {
    // a GitHub release tarball: look up the latest version, download the platform asset, unpack into ext/bin
    info(tr(`${bin} 최신 릴리스 확인 중`, `Checking the latest ${bin} release`) + ` (${plan.repo})`);
    const rel = (await (await fetch(`https://api.github.com/repos/${plan.repo}/releases/latest`, { headers: { "user-agent": "zaevis" } })).json()) as { tag_name?: string; assets?: Array<{ name: string; browser_download_url: string }> };
    const version = (rel.tag_name ?? "").replace(/^v/, "");
    const wanted = plan.asset(version);
    const asset = rel.assets?.find((a) => a.name === wanted) ?? rel.assets?.find((a) => wanted !== null && a.name.endsWith(wanted.replace(/^[^-]+-[^-]+-/, "")));
    if (!asset) die(tr(`릴리스에서 ${wanted} 를 찾지 못했습니다`, `${wanted} is not in the release`) + `: ${rel.assets?.map((a) => a.name).join(", ") ?? tr("자산 없음", "no assets")}`);
    mkdirSync(plan.dir, { recursive: true });
    const tgz = join(plan.dir, asset.name);
    info(tr(`${asset.name} 내려받는 중`, `Downloading ${asset.name}`));
    writeFileSync(tgz, Buffer.from(await (await fetch(asset.browser_download_url)).arrayBuffer()));
    await exec("tar", ["-xzf", tgz, "-C", plan.dir]);
    unlinkSync(tgz);
    // the binary may sit in a versioned folder inside the tarball
    for (const entry of readdirSync(plan.dir)) {
      const nested = join(plan.dir, entry, bin);
      if (entry !== bin && existsSync(nested)) {
        try {
          unlinkSync(join(plan.dir, bin));
        } catch {}
        symlinkSync(nested, join(plan.dir, bin));
      }
    }
    const b = join(plan.dir, bin);
    if (existsSync(b)) await exec("chmod", ["+x", b]);
  }
  const found = findBin(bin);
  if (!found) die(tr(`${bin} 설치가 끝났지만 실행 파일을 찾지 못했습니다`, `${bin} installed, but its executable was not found`) + ` (${extBinDir()}, ${extNpmBinDir()})`);
  say(`${G("✓")} ${tr(`${bin} 설치 완료`, `${bin} installed`)}: ${found}`);
  say(tr("  이제 그 도구에서 로그인·수집을 한 번 한 뒤 앱의 연결 탭에서 연결하세요.", "  Now sign in and collect once in that tool, then connect it in the app's Connect tab."));
}

async function doctor(): Promise<void> {
  let ok = true;
  const check = (name: string, hint: string, versionArgs = ["--version"]) => {
    const bin = which(name);
    if (!bin) {
      say(`${R("✗")} ${name}  ${D(hint)}`);
      ok = false;
      return;
    }
    const v = spawnSync(bin, versionArgs, { encoding: "utf8", shell: WIN && bin.endsWith(".cmd") }).stdout?.split("\n")[0] ?? "";
    say(`${G("✓")} ${name}  ${D(v.trim())}`);
  };
  check("node", "https://nodejs.org (24 이상)", ["-v"]);
  check("flutter", "https://docs.flutter.dev/get-started/install");
  check("cargo", "https://rustup.rs (MinSync 빌드용)");
  check("protoc", "protobuf (MinSync 빌드용)");
  check("cmake", "cmake (MinSync 빌드용)");
  check("minsync", "zaevis setup이 빌드합니다");
  const wx = join(STATE, "ext", "whisperx", WIN ? "Scripts" : "bin", WIN ? "whisperx.exe" : "whisperx");
  say(existsSync(wx) || which("whisperx") ? `${G("✓")} whisperx` : `${D("○")} whisperx  ${D("선택: zaevis ext install whisperx")}`);
  const kiwi = probeKiwi();
  say(kiwi.installed ? `${G("✓")} kiwi  ${D(`${kiwi.library} (한국어 형태소 검색)`)}` : `${D("○")} kiwi  ${D("선택: zaevis ext install kiwi — 활용형 키워드 검색")}`);
  if (existsSync(join(STATE, "config.json"))) say(`${G("✓")} 설정  ${D(join(STATE, "config.json"))}`);
  else {
    say(`${R("✗")} 설정  ${D("zaevis setup 필요")}`);
    ok = false;
  }
  await serverStatus();
  const st = await scheduleStatus();
  say(st.installed ? `${G("●")} 매일 ${st.dailyAt} 수집·색인 ${st.loaded ? "" : D("(등록됐지만 로드되지 않음)")}` : `${D("○")} 예약 없음 ${st.hint ? D(st.hint) : ""}`);
  if (!ok) process.exitCode = 1;
}

// ── dispatch ───────────────────────────────────────────────────────────────

async function main(argv: string[]): Promise<void> {
  const [cmd = "help", ...rest] = argv;
  switch (cmd) {
    case "run": {
      const [target, ...opts] = rest;
      switch (target) {
        case "cli":
          await serverStart();
          process.exitCode = await child("cli.ts", ["repl"]);
          return;
        case "web":
          if (!BUNDLED && (opts[0] === "--rebuild" || webStale())) await buildWeb();
          await serverStart();
          say(`${G("●")} ${url()}`);
          openUrl(url());
          return;
        case "app": {
          if (BUNDLED) {
            const bundle = appBundle();
            if (bundle) spawn("open", [bundle], { stdio: "ignore" }).unref();
            else openUrl(url());
            return;
          }
          await serverStart();
          if (opts[0] === "--release") {
            await buildApp();
            openBuiltApp();
            return;
          }
          const flutter = needFlutter();
          const dev = hostDevice();
          ensurePlatform(dev);
          await exec(flutter, ["run", "-d", dev, ...opts], { cwd: APP });
          return;
        }
        case "server":
          needNode();
          process.exitCode = await child("main.ts", []);
          return;
        default:
          die("사용법: zaevis run cli|web|app|server");
      }
      return;
    }
    case "build":
      if (rest[0] === "web") return buildWeb();
      if (rest[0] === "app") return buildApp();
      die("사용법: zaevis build web|app");
      return;
    case "search": case "s": case "ask": case "a": case "log": case "l": case "projects": case "p": case "project": case "summary": case "index": case "add": case "inbox": case "digest": case "report":
      await serverStart();
      needNode();
      process.exitCode = await child("cli.ts", [cmd, ...rest]);
      return;
    case "sources": case "schedule": case "ingest": case "redact": case "remote":
      needNode();
      process.exitCode = await child("cli.ts", [cmd, ...rest]);
      return;
    case "daily":
      needNode();
      process.exitCode = await child("daily.ts", rest);
      return;
    case "collect": {
      needNode();
      const args: string[] = [];
      for (const a of rest) a.startsWith("--") ? args.push(a) : args.push("--source", a);
      process.exitCode = await child("daily.ts", args);
      return;
    }
    case "ext":
      if (rest[0] === "install" && rest[1] === "whisperx") return extInstallWhisperx();
      if (rest[0] === "install" && rest[1] === "kiwi") return extInstallKiwi(rest.includes("--force"));
      if (rest[0] === "install" && rest[1] === "diarize") return extInstallDiarize();
      if (rest[0] === "install" && rest[1]) return extInstallCli(rest[1]);
      die("사용법: zaevis ext install whisperx | kiwi [--force] | <외부 소스 CLI: slacrawl, notcrawl, rclone …>");
      return;
    case "start":
      await serverStart();
      await serverStatus();
      return;
    case "stop":
      return serverStop();
    case "status":
      return serverStatus();
    case "logs":
      return logsFollow();
    case "setup": {
      let opts;
      try {
        opts = parseSetupArgs(rest);
      } catch (err) {
        die((err as Error).message);
      }
      needNode();
      await runSetup(opts!, { root: ROOT });
      return;
    }
    case "install":
      return cmdInstall();
    case "doctor":
      return doctor();
    case "help": case "-h": case "--help":
      return usage();
    default:
      usage();
      die(`알 수 없는 명령: ${cmd}`);
  }
}

try {
  await main(process.argv.slice(2));
} catch (err) {
  die((err as Error).message);
}
