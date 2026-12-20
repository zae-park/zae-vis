import test from "node:test";
import assert from "node:assert/strict";
import { noAgentReason } from "../src/digest.ts";
import { updateDigestConfig, type AppConfig } from "../src/config.ts";

test("switching modes restores the pin, fallback order and excluded agents independently", () => {
  const normal: AppConfig["digest"] = {
    subscriptionOnly: false, agent: "openrouter", order: ["openrouter","gemini","claude","cursor","codex"],
    skip: ["cursor"], weekly: true, daily: true, model: "custom", review: true,
  };
  const first = updateDigestConfig(normal, { subscriptionOnly: true });
  assert.equal(first.agent, "auto");
  const edited = updateDigestConfig(first, { order: ["codex","claude"], skip: ["claude"], daily: false });
  const restored = updateDigestConfig(JSON.parse(JSON.stringify(edited)), { subscriptionOnly: false });
  assert.equal(restored.agent, normal.agent);
  assert.deepEqual(restored.order, normal.order);
  assert.deepEqual(restored.skip, normal.skip);
  assert.equal(restored.daily, false);
  const again = updateDigestConfig(restored, { subscriptionOnly: true });
  assert.deepEqual(again, edited);
});

test("account-only recovery never asks for an API key", () => {
  const reason = noAgentReason([{id:"codex", title:"Codex", accountOnly:true, available:false, detail:""}]);
  assert.match(reason, /Codex CLI/);
  assert.doesNotMatch(reason, /OpenRouter|Gemini/);
});
