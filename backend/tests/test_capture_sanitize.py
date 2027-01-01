"""Issue #7 A2: masking and size limits for automatic capture. Token shapes are joined at run
time so the public repository's secret scanning does not flag synthetic values."""

import dataclasses

import pytest

from zaevis.domain.sanitize import (
    MAX_INPUT_BYTES,
    Sanitized,
    SanitizePolicy,
    SizeClass,
    TooLarge,
    find_secrets,
    sanitize,
)


def j(*parts: str) -> str:
    return "".join(parts)


def rep(ch: str, n: int) -> str:
    return ch * n


CASES = [
    ("bearer", j("Authorization: Bearer ", rep("a", 24)), "Bearer ***"),
    ("jwt", j("eyJ", "hbGciOiJIUzI1NiJ9", ".", "eyJ", "zdWIiOiIxMjM0NSJ9", ".", "abcdefghijKLMN"), "jwt***"),
    ("zaevis-agent", j("zae_agent_", rep("b", 20)), "zae_agent_***"),
    ("sk", j("sk-proj-", rep("c", 24)), "sk-***"),
    ("sk", j("sk-or-v1-", rep("1", 40)), "sk-***"),
    ("stripe", j("sk_", "live_", rep("d", 24)), "stripe***"),
    ("github", j("ghp_", rep("e", 30)), "gh_***"),
    ("gitlab", j("glpat-", rep("f", 20)), "glpat-***"),
    ("npm", j("npm_", rep("G", 36)), "npm_***"),
    ("aws", j("AKIA", rep("H", 16)), "AKIA***"),
    ("slack", j("xoxb-", rep("9", 20)), "xox-***"),
    ("slack-webhook", j("https://hooks.slack.com/services/", "T0000/B0000/", rep("i", 24)), "services/***"),
    ("discord-webhook", j("https://discord.com/api/webhooks/123456/", rep("k", 30)), "webhooks/123456/***"),
    ("telegram", j("123456789:", rep("L", 35)), "123456789:***"),
    ("databricks", j("dapi", rep("0", 32)), "dapi***"),
    ("google", j("AIza", rep("m", 35)), "AIza***"),
    ("google-oauth", j("ya29.", rep("n", 30)), "ya29.***"),
    ("huggingface", j("hf_", rep("o", 24)), "hf_***"),
    ("mysql-p", j("mysql -u root -p", "hunter22", " db"), "-p*** db"),
    ("key-value", j("export API_KEY=", rep("p", 20)), "API_KEY=***"),
    ("url-password", j("https://user:", "pw1234", "@host/x"), "user:***@"),
]


@pytest.mark.parametrize(("rule", "secret", "masked"), CASES)
def test_each_rule_masks_and_reports_only_its_name(rule: str, secret: str, masked: str) -> None:
    out = sanitize(f"앞 {secret} 뒤")
    assert masked in out.text
    assert secret not in out.text
    assert out.report.count(rule) >= 1
    assert secret not in repr(out.report), "reports carry names and counts, never values"


def test_private_key_block() -> None:
    block = j("-----BEGIN ", "OPENSSH PRIVATE KEY-----\n", rep("x", 80), "\n-----END ", "OPENSSH PRIVATE KEY-----")
    out = sanitize(f"키:\n{block}\n끝")
    assert "[PRIVATE KEY]" in out.text and rep("x", 80) not in out.text


def test_high_entropy_tokens_but_not_hex_or_words() -> None:
    token = j("Q9x", "Lm2", "Vb7", "Tn4", "Rk8", "Zp1", "Wc6", "Hy3", "Js5", "Dg0", "Fq")  # 32 mixed chars
    out = sanitize(f"value {token} here")
    assert token not in out.text and out.report.count("high-entropy") == 1
    sha = "4f2a9c" * 7  # 42 hex chars, a git SHA shape
    plain = "a" * 40
    kept = sanitize(f"commit {sha} {plain} internationalization-considerations")
    assert sha in kept.text and plain in kept.text and kept.report.masked == ()
    off = sanitize(token, policy=SanitizePolicy(entropy=False))
    assert off.text == token


def test_ordinary_text_is_unchanged() -> None:
    for plain in ("회의 3시: 색인 누락 확인", "git push -u origin main", "token 개수 세기", "mysql -u root -p", "한국어 문장입니다."):
        out = sanitize(plain)
        assert out.text == plain and out.report.masked == () and not out.report.truncated


def test_idempotent() -> None:
    raw = j("API_KEY=", rep("z", 20), " Bearer ", rep("y", 20), " https://u:", "pw123", "@h/ ", "ghp_", rep("w", 30))
    once = sanitize(raw)
    twice = sanitize(once.text)
    assert twice.text == once.text and twice.report.masked == ()
    assert find_secrets(once.text) == {}


def test_controls_removed_tabs_and_newlines_kept() -> None:
    out = sanitize("a\x00b\x07c\td\ne\r\n")
    assert out.text == "abc\td\ne\r\n" and out.report.removed_controls == 2


def test_cut_keeps_head_and_tail_within_limit_on_utf8_boundaries() -> None:
    text = "시작" + "가" * 3000 + "끝말"
    out = sanitize(text, SizeClass.EXCERPT)
    assert len(out.text.encode()) <= SizeClass.EXCERPT
    assert out.text.startswith("시작") and out.text.endswith("끝말")
    assert "bytes omitted" in out.text and out.report.truncated
    assert out.report.omitted_bytes + len(out.text.encode()) > len(text.encode()) - 64
    out.text.encode().decode()  # still valid UTF-8


def test_masking_happens_before_the_cut() -> None:
    secret = j("ghp_", rep("s", 36))
    text = "x" * (SizeClass.EXCERPT // 2 - 10) + secret + "y" * SizeClass.EXCERPT
    out = sanitize(text, SizeClass.EXCERPT)
    assert "ghp_" + "s" * 5 not in out.text, "no fragment of the secret survives the cut"


def test_too_large_input_is_refused_before_matching() -> None:
    with pytest.raises(TooLarge):
        sanitize("a" * (MAX_INPUT_BYTES + 1))
    with pytest.raises(TooLarge):
        find_secrets("a" * (MAX_INPUT_BYTES + 1))


def test_custom_patterns_are_bounded_and_named() -> None:
    policy = SanitizePolicy.with_custom((r"PROJ-\d{4}",), revision=2)
    out = sanitize("ticket PROJ-1234 done", policy=policy)
    assert out.text == "ticket [CUSTOM] done" and out.report.count("custom-1") == 1 and out.report.policy_revision == 2
    for bad in ((r"(",), ("",), ("a" * 201,), tuple("x" for _ in range(33))):
        with pytest.raises(ValueError):
            SanitizePolicy.with_custom(bad)


def test_sanitized_cannot_be_forged() -> None:
    real = sanitize("hello")
    with pytest.raises(TypeError):
        Sanitized("raw secret", real.report)
    with pytest.raises(TypeError):
        dataclasses.replace(real, text="raw secret")
    with pytest.raises(TypeError):
        Sanitized("raw secret", real.report, real.seal)
    assert dataclasses.replace(real).text == "hello", "an unchanged copy is still valid"
