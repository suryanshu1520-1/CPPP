#!/usr/bin/env python3
"""Scan for credentials before they reach a commit.

Exists because a live Cloudflare R2 access key + secret went into
cline_inbox/tasks.md, were pushed to a public GitHub repo, and sat there for 12
days. Agents write task files with credentials pasted in; this catches that.

  python scripts/secret_scan.py --staged     # pre-commit hook path
  python scripts/secret_scan.py --all        # sweep the working tree

Exit 1 on any finding, so the commit aborts.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# (label, pattern, min_entropy_required)
PATTERNS = [
    ("Cloudflare R2 / AWS secret access key", re.compile(r"\b[0-9a-f]{64}\b"), True),
    ("Cloudflare R2 / AWS access key id", re.compile(r"\b[0-9a-f]{32}\b"), True),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), False),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"), False),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), False),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), False),
    ("OpenAI/Anthropic-style key", re.compile(r"\b(?:sk|sk-ant)-[A-Za-z0-9_\-]{20,}\b"), False),
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"), False),
    ("credential assignment", re.compile(
        r"(?i)\b(secret[_ ]?access[_ ]?key|access[_ ]?key[_ ]?id|api[_ ]?key|auth[_ ]?token|"
        r"password|passwd|client[_ ]?secret)\b\s*[:=]\s*[\"']?[A-Za-z0-9/+_\-]{16,}"), False),
]

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".next", "dist", "build", "turso_cli", "evidence_html"}
SKIP_SUFFIX = {".db", ".db-shm", ".db-wal", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf",
               ".woff", ".woff2", ".ttf", ".zip", ".gz", ".exe", ".lock", ".html"}
# Hex-looking strings that are legitimately in this repo: content hashes, git sha,
# and the MD5-of-URL primary keys the raw archives use.
ALLOW_CONTEXT = re.compile(
    r"(?i)\b(sha256|sha-256|sha1|md5|checksum|hash|internal_id|digest|integrity|etag|commit|revision)\b")

# A 32-hex string inside an R2 endpoint hostname is the Cloudflare ACCOUNT ID,
# which is an identifier, not a credential (Cloudflare publishes it in the S3
# endpoint URL). Flagging it would fire on correct code that keeps real keys in
# env, and a scanner that cries wolf on correct code gets bypassed.
ACCOUNT_ID_IN_ENDPOINT = re.compile(r"[0-9a-f]{32}\.r2\.cloudflarestorage\.com")


def is_account_identifier(line, token):
    return any(m.group(0).startswith(token) for m in ACCOUNT_ID_IN_ENDPOINT.finditer(line))


def entropy_ok(s):
    """Reject low-variety strings — repeated or sequential hex is a hash-ish artifact."""
    return len(set(s.lower())) >= 8


def scan_text(path, text):
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        if len(line) > 2000:
            continue
        for label, pat, needs_entropy in PATTERNS:
            for m in pat.finditer(line):
                tok = m.group(0)
                if needs_entropy and not entropy_ok(tok):
                    continue
                if ALLOW_CONTEXT.search(line):
                    continue
                if is_account_identifier(line, tok):
                    continue
                if "REDACTED" in line.upper():
                    continue
                hits.append((path, i, label, tok[:12] + "..." if len(tok) > 15 else tok))
    return hits


def staged_files():
    out = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
                         capture_output=True, text=True, cwd=REPO)
    return [REPO / p for p in out.stdout.split("\n") if p.strip()]


def all_files():
    """Tracked + untracked files, honouring .gitignore.

    Ignored files are skipped deliberately: .env is where credentials *belong*,
    and flagging it on every sweep trains people to ignore this tool. Only
    content that can actually reach a commit is in scope.
    """
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, text=True, cwd=REPO)
    if out.returncode == 0:
        for rel in out.stdout.split("\n"):
            if rel.strip():
                p = REPO / rel.strip()
                if p.is_file() and not (SKIP_DIRS & set(p.parts)) and p.suffix.lower() not in SKIP_SUFFIX:
                    yield p
        return
    for p in REPO.rglob("*"):        # non-git fallback
        if p.is_file() and not (SKIP_DIRS & set(p.parts)) and p.suffix.lower() not in SKIP_SUFFIX:
            yield p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    files = staged_files() if args.staged else list(all_files())

    hits = []
    for f in files:
        if not f.is_file() or f.suffix.lower() in SKIP_SUFFIX or (SKIP_DIRS & set(f.parts)):
            continue
        try:
            hits += scan_text(f.relative_to(REPO).as_posix(), f.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue

    if hits:
        print("\n  POSSIBLE CREDENTIALS FOUND — commit blocked\n")
        for path, line, label, tok in hits[:40]:
            print(f"  {path}:{line}  {label}: {tok}")
        if len(hits) > 40:
            print(f"  ... and {len(hits) - 40} more")
        print("\n  Move the value to an environment variable. If this is a false positive,")
        print("  commit with --no-verify, or add a context word (sha256/hash/internal_id).\n")
        return 1
    print(f"secret scan clean ({len(files)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
