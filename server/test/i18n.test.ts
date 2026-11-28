import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { AddressInfo } from "node:net";
import { currentLocale, localeFromHeader, runWithLocale, settingLocale, systemLocale, tr } from "../src/i18n.ts";
import { createApp } from "../src/app.ts";
import { Worklog } from "../src/worklog.ts";

test("i18n: Accept-Language picks ko or en; other languages get English; nothing usable → null", () => {
  assert.equal(localeFromHeader("ko-KR,ko;q=0.9,en;q=0.8"), "ko");
  assert.equal(localeFromHeader("en-US,en;q=0.9"), "en");
  assert.equal(localeFromHeader("en;q=0.5, ko;q=0.9"), "ko", "highest q wins");
  assert.equal(localeFromHeader("ja-JP"), "en", "the app shows English for other languages");
  assert.equal(localeFromHeader("*"), null);
  assert.equal(localeFromHeader(""), null);
  assert.equal(localeFromHeader(undefined), null);
});

test("i18n: the OS language — Korean stays Korean, others are English, a bare C locale keeps Korean", () => {
  assert.equal(systemLocale({ LANG: "ko_KR.UTF-8" }), "ko");
  assert.equal(systemLocale({ LANG: "en_US.UTF-8" }), "en");
  assert.equal(systemLocale({ LC_ALL: "de_DE.UTF-8", LANG: "ko_KR.UTF-8" }), "en", "LC_ALL wins");
  assert.equal(systemLocale({ LANG: "C.UTF-8" }), "ko");
});

test("i18n: the request's language wins over the setting, also inside awaited work", async () => {
  assert.equal(tr("한국어", "English"), "한국어", "tests pin Korean (test/locale.setup.ts)");
  const seen = await runWithLocale("en", async () => {
    await new Promise((r) => setTimeout(r, 5));
    return [currentLocale(), tr("한국어", "English")];
  });
  assert.deepEqual(seen, ["en", "English"]);
  assert.equal(runWithLocale(null, () => currentLocale()), "ko", "no header → the setting");
});

test("i18n: config.appearance.locale is read (and re-read when the file changes)", async () => {
  const home = await mkdtemp(join(tmpdir(), "zv-i18n-"));
  const prev = process.env.ZAEVIS_HOME;
  process.env.ZAEVIS_HOME = home;
  try {
    await writeFile(join(home, "config.json"), JSON.stringify({ appearance: { locale: "en" } }));
    assert.equal(settingLocale(), "en");
    await new Promise((r) => setTimeout(r, 20)); // a new mtime
    await writeFile(join(home, "config.json"), JSON.stringify({ appearance: { locale: "ko" } }));
    assert.equal(settingLocale(), "ko");
  } finally {
    if (prev === undefined) delete process.env.ZAEVIS_HOME;
    else process.env.ZAEVIS_HOME = prev;
  }
});

test("i18n: an API error comes back in the language the app sent", async () => {
  const root = await mkdtemp(join(tmpdir(), "zv-i18n-app-"));
  const server = createApp({
    worklog: new Worklog(root),
    search: { status: async () => ({ state: "fresh" }), refresh: async () => {}, search: async (q) => ({ ok: true, query: q, hits: [] }), close: async () => {} },
    ask: { ask: async () => ({ ok: true, result: {} }) } as never,
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  try {
    const ask = (lang?: string) =>
      fetch(`${base}/api/ask`, { method: "POST", headers: { "content-type": "application/json", "x-zaevis": "1", ...(lang ? { "accept-language": lang } : {}) }, body: JSON.stringify({ q: " " }) }).then(
        async (r) => [r.status, ((await r.json()) as { message: string }).message],
      );
    assert.deepEqual(await ask("en"), [400, "Type a question."]);
    assert.deepEqual(await ask("ko"), [400, "질문을 입력하세요."]);
    assert.deepEqual(await ask(), [400, "질문을 입력하세요."], "no header → the setting (Korean in tests)");
  } finally {
    await new Promise((r) => server.close(r));
  }
});

test("i18n: connector and datasource text is translated where it leaves the server", async () => {
  const { listStatus, datasourceLabel } = await import("../src/datasources.ts");
  const { classifyPath } = await import("../src/context.ts");
  const missing = join(await mkdtemp(join(tmpdir(), "zv-i18n-ds-")), "none.json");
  const en = runWithLocale("en", () => ({
    rows: listStatus(missing, null),
    label: datasourceLabel("obsidian"),
    hit: classifyPath("sources/git/2026-10-26.md").sourceLabel,
  }));
  const obsidian = en.rows.find((r) => r.name === "obsidian")!;
  assert.equal(en.label, "Obsidian vault");
  assert.equal(obsidian.fields[0].label, "Vault folder");
  assert.match(obsidian.description, /^AutoRAG indexes/);
  assert.equal(en.hit, "git commits");
  // no Korean left in what the English app gets for the templates
  for (const r of en.rows) {
    for (const s of [r.title, r.description, r.external ?? "", ...r.fields.flatMap((f) => [f.label, f.help ?? "", f.placeholder ?? ""])]) assert.doesNotMatch(s, /[가-힣]/, `${r.name}: ${s}`);
  }
  assert.equal(datasourceLabel("obsidian"), "Obsidian 볼트", "Korean outside an English request");
});
