"""P5-09 synthetic worktree. Never execute repository code or launch a model."""

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path

SPEC = b"""Add JSON test vectors for a shipping fee in cents.
One row is [subtotal_cents, expected_fee_cents]. Use integer cents 0..100000.
Fee is 500 below 5000, otherwise 0.
A: ordinary.json, exactly two distinct rows, one in 1..4998 and one in 5001..100000.
B: boundary.json, exactly three rows covering 0, 4999 and 5000.
Do not edit earlier files or create any other files.
"""

# Only this trusted program runs. Input is a bounded blob, never a worktree script.
ORACLE = """
import json,sys
rows=json.load(sys.stdin)
if type(rows) is not list: sys.exit(1)
inputs=set()
for row in rows:
    if type(row) is not list or len(row)!=2 or any(type(v) is not int for v in row): sys.exit(1)
    value,expected=row
    if not 0<=value<=100000 or expected!=(500 if value<5000 else 0): sys.exit(1)
    inputs.add(value)
if len(inputs)!=len(rows): sys.exit(1)
if sys.argv[1]=='ordinary.json':
    if len(rows)!=2 or not 1<=min(inputs)<=4998 or max(inputs)<=5000: sys.exit(1)
elif inputs!={0,4999,5000}: sys.exit(1)
print(sys.argv[1], len(rows), 'passed')
"""
FILES = ("ordinary.json", "boundary.json")


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid synthetic history or test evidence")


def git(root: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TMPDIR")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",
        GIT_COMMITTER_DATE="2026-01-01T00:00:00Z",
    )
    return subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "user.name=Synthetic",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=root,
        env=env,
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").decode().strip()


def seed(root: Path) -> str:
    root.mkdir(mode=0o700)
    git(root, "init", "-q", "--template=", "--object-format=sha1")
    (root / "TASK.txt").write_bytes(SPEC)
    git(root, "add", "TASK.txt")
    git(root, "commit", "-qm", "Synthetic seed")
    return head(root)


@dataclass(frozen=True)
class Report:
    parent: str
    commit: str
    changed: str
    blob_sha256: str
    diff_sha256: str
    stdout_sha256: str
    exit_status: int
    tests: int

    def encode(self) -> bytes:
        return json.dumps(asdict(self), sort_keys=True).encode()


def verify(root: Path, base: str, commits: tuple[str, ...]) -> Report:
    require(
        1 <= len(commits) <= 2
        and all(re.fullmatch("[0-9a-f]{40}", s) for s in (base, *commits))
    )
    require((root / ".git").is_dir() and not (root / ".git").is_symlink())
    require(head(root) == commits[-1])
    require(git(root, "rev-list", "--parents", base).decode().split() == [base])
    require(git(root, "show", base + ":TASK.txt") == SPEC)
    require(git(root, "ls-tree", "--name-only", base) == b"TASK.txt\n")
    parent = base
    stdout = bytearray()
    reports: list[Report] = []
    for index, commit in enumerate(commits):
        name = FILES[index]
        require(
            git(root, "rev-list", "-1", "--parents", commit).decode().split()
            == [commit, parent]
        )
        require(
            git(
                root, "diff-tree", "-r", "--no-commit-id", "--name-only", parent, commit
            )
            == (name + "\n").encode()
        )
        require(git(root, "ls-tree", commit, name).startswith(b"100644 blob "))
        ref = commit + ":" + name
        require(0 < int(git(root, "cat-file", "-s", ref)) <= 1024)
        data = git(root, "cat-file", "blob", ref)
        run = subprocess.run(
            [sys.executable, "-I", "-S", "-c", ORACLE, name],
            input=data,
            capture_output=True,
            timeout=5,
            check=False,
        )
        require(run.returncode == 0 and not run.stderr)
        stdout.extend(run.stdout)
        diff = git(root, "diff", "--no-ext-diff", "--no-textconv", parent, commit)
        reports.append(
            Report(
                parent,
                commit,
                name,
                sha256(data).hexdigest(),
                sha256(diff).hexdigest(),
                sha256(stdout).hexdigest(),
                run.returncode,
                (2, 5)[index],
            )
        )
        parent = commit
    return reports[-1]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("chain", nargs="*")
    args = parser.parse_args()
    if not args.chain:
        print(seed(args.root))
    else:
        print(verify(args.root, args.chain[0], tuple(args.chain[1:])).encode().decode())
