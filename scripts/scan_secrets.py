"""Scan the repo and its whole git history for secrets (API keys, tokens, private keys, passwords).

    .venv/Scripts/python.exe scripts/scan_secrets.py            # this repo
    .venv/Scripts/python.exe scripts/scan_secrets.py --repo PATH

It reports WHERE something looks like a secret and WHAT kind, never the secret itself: each finding shows
a short fingerprint (sha256 prefix and length) so two findings of the same value can be matched up.
Files named .env / .env.* (except .env.example) are never opened: if one is tracked or was ever committed,
that alone is reported. Exit code 0 = nothing found, 1 = findings, 2 = not a git repo.

What is scanned: every file git tracks now, and every file version (blob) in any commit on any branch or
tag. Each blob is read once, so a key that was committed and deleted later is still found.
"""
import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import PurePosixPath

# (kind, regex). Group 1, if present, is the secret; otherwise the whole match.
PATTERNS = [
    ("Anthropic API key", re.compile(r"\b(sk-ant-[A-Za-z0-9_\-]{20,})")),
    ("OpenAI-style API key", re.compile(r"\b(sk-(?:proj-)?[A-Za-z0-9]{32,})\b")),
    ("AWS access key id", re.compile(r"\b((?:AKIA|ASIA)[0-9A-Z]{16})\b")),
    ("GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("Slack token", re.compile(r"\b(xox[abprs]-[A-Za-z0-9\-]{10,})\b")),
    ("Google API key", re.compile(r"\b(AIza[0-9A-Za-z_\-]{35})\b")),
    ("Telegram bot token", re.compile(r"\b(\d{8,10}:[A-Za-z0-9_\-]{35})\b")),
    ("Private key", re.compile(r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----)")),
    ("Database URL with a password", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^:\s/@]+:([^@\s/]{4,})@")),
    ("Map / routing API key", re.compile(r"(?i)\b(?:TOMTOM|HERE)_API_KEY\s*[=:]\s*['\"]?([A-Za-z0-9_\-]{20,})")),
    ("Secret in an assignment", re.compile(
        r"(?i)(?:api[_\-]?key|secret|token|passw(?:or)?d|pwd|demo_key)[\w\-]*['\"]?\s*[:=]\s*['\"]([^'\"\s]{8,})['\"]")),
]

# Text a match always contains (compared in lower case). A file without it can skip that pattern: same findings, faster.
MARKERS = {"Anthropic API key": ("sk-ant-",), "OpenAI-style API key": ("sk-",), "AWS access key id": ("akia", "asia"),
           "GitHub token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"), "Slack token": ("xox",),
           "Google API key": ("aiza",), "Private key": ("private key",), "Database URL with a password": ("://",),
           "Map / routing API key": ("_api_key",)}


def patterns_for(text):
    """The patterns that hit somewhere in this text; only those are then looked up line by line."""
    low = text.lower()
    return [(kind, rx) for kind, rx in PATTERNS
            if (kind not in MARKERS or any(m in low for m in MARKERS[kind])) and rx.search(text)]


# Values that look like secrets but are fine: placeholders, env lookups and the public local demo defaults.
ALLOW = [
    re.compile(r"^fleetmind-(?:super|admin|employee|driver)$"),     # local demo defaults, public on purpose
    re.compile(r"^(?:deploy-pass-1|secret-pass-9)$"),     # made up, in an old version of tests/test_restart.py; only these two
    re.compile(r"^hunter2$"),     # made up, for the reserved host db.example in tests/test_status.py; only this one
    re.compile(r"^browser-check-1$"),     # made up, for the throwaway accounts of scripts/browser_check.py; only this one
    re.compile(r"(?i)^(?:x+|\*+|\.+|<[^>]*>|\$\{?[\w.]+\}?|your[_\-].*|changeme|example.*|placeholder.*|dummy.*|test.*|fake.*)$"),
    re.compile(r"(?i)(?:os\.getenv|os\.environ|process\.env|import\.meta\.env)"),
    re.compile(r"^(?:current-password|new-password|password|username)$"),
]

SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".woff", ".woff2", ".ttf", ".otf", ".eot",
            ".zip", ".gz", ".mp4", ".mp3", ".db", ".sqlite", ".pyc", ".lock"}
MAX_BYTES = 5_000_000


def is_env_file(path):
    name = PurePosixPath(path).name.lower()
    return (name == ".env" or name.startswith(".env.")) and name != ".env.example"


def fingerprint(value):
    return f"sha256:{hashlib.sha256(value.encode('utf-8', 'replace')).hexdigest()[:10]}, {len(value)} chars"


def allowed(value):
    return any(rx.search(value) for rx in ALLOW)


def scan_text(text):
    """[(line number, kind, secret)] for one file's text. The secret is only used for the fingerprint."""
    found, patterns = [], patterns_for(text)
    if not patterns:
        return found
    for n, line in enumerate(text.splitlines(), 1):
        if len(line) > 20000:            # minified bundles: scan in pieces so one huge line stays cheap
            pieces = [line[i:i + 20000] for i in range(0, len(line), 19000)]
        else:
            pieces = [line]
        seen = set()
        for piece in pieces:
            for kind, rx in patterns:
                for m in rx.finditer(piece):
                    value = m.group(1) if m.groups() else m.group(0)
                    if not value or allowed(value) or (kind, value) in seen:
                        continue
                    if kind == "Secret in an assignment" and not _looks_secret(value):
                        continue
                    seen.add((kind, value))
                    found.append((n, kind, value))
    return found


def _looks_secret(value):
    """Assignments are noisy: keep values with letters and digits (or symbols) that aren't plain words."""
    if re.fullmatch(r"[a-z]+(?:[_\-][a-z]+)*", value):     # snake_case / kebab-case names
        return False
    if re.fullmatch(r"[A-Za-z_][\w.]*\(.*", value) or value.startswith(("http://", "https://", "/", "--", "var(")):
        return False
    return bool(re.search(r"\d", value) or re.search(r"[^\w\-]", value))


def git(repo, *args, input_bytes=None):
    return subprocess.run(["git", "-C", repo, *args], input=input_bytes, capture_output=True, check=True).stdout


def skip_path(path):
    return PurePosixPath(path).suffix.lower() in SKIP_EXT


def read_blobs(repo, shas):
    """{sha: bytes} for the given blob ids, read in one `git cat-file --batch` call."""
    if not shas:
        return {}
    out = git(repo, "cat-file", "--batch", input_bytes=("\n".join(shas) + "\n").encode())
    blobs, i = {}, 0
    while i < len(out):
        nl = out.index(b"\n", i)
        header = out[i:nl].decode().split()
        if len(header) < 3 or header[1] == "missing":
            i = nl + 1
            continue
        size = int(header[2])
        blobs[header[0]] = out[nl + 1:nl + 1 + size]
        i = nl + 1 + size + 1
    return blobs


def scan_repo(repo):
    """{"findings": [...], "env_files": [...], "files": n, "blobs": n}. No finding holds the secret."""
    findings, env_files = [], set()
    # 1) the files git tracks now (working copy)
    tracked = [p for p in git(repo, "ls-files", "-z").decode("utf-8", "replace").split("\0") if p]
    for path in tracked:
        if is_env_file(path):
            env_files.add(f"{path} (tracked now)")
            continue
        if skip_path(path):
            continue
        try:
            with open(f"{repo}/{path}", "rb") as f:
                data = f.read(MAX_BYTES)
        except OSError:
            continue
        if b"\0" in data[:8000]:
            continue
        for n, kind, value in scan_text(data.decode("utf-8", "replace")):
            findings.append({"where": f"{path}:{n}", "kind": kind, "fingerprint": fingerprint(value), "in": "files"})
    # 2) every file version in the history (each blob once)
    paths = {}
    for line in git(repo, "rev-list", "--all", "--objects").decode("utf-8", "replace").splitlines():
        sha, _, path = line.partition(" ")
        if path and sha not in paths:
            paths[sha] = path
    want = []
    for sha, path in paths.items():
        if is_env_file(path):
            env_files.add(f"{path} (in history, blob {sha[:8]})")
        elif not skip_path(path):
            want.append(sha)
    current = {row.split()[1] for row in git(repo, "ls-files", "-s", "-z").decode("utf-8", "replace").split("\0")
               if row.strip()}
    blobs_scanned = 0
    for start in range(0, len(want), 500):
        for sha, data in read_blobs(repo, want[start:start + 500]).items():
            if not data or b"\0" in data[:8000] or len(data) > MAX_BYTES:
                continue
            blobs_scanned += 1
            if sha in current:
                continue                     # same content as a tracked file: already reported above
            for n, kind, value in scan_text(data.decode("utf-8", "replace")):
                findings.append({"where": f"{paths[sha]}:{n} (old version, blob {sha[:8]})", "kind": kind,
                                 "fingerprint": fingerprint(value), "in": "history"})
    return {"findings": findings, "env_files": sorted(env_files), "files": len(tracked), "blobs": blobs_scanned}


def report(result, out=sys.stdout):
    f, env = result["findings"], result["env_files"]
    print(f"Scanned {result['files']} tracked files and {result['blobs']} file versions in the git history.", file=out)
    if env:
        print(f"\n.env files committed ({len(env)}). Their contents were not opened; rotate every key in them:", file=out)
        for e in env:
            print(f"  - {e}", file=out)
    if f:
        print(f"\nPossible secrets ({len(f)}). Values are not shown, only a fingerprint:", file=out)
        for x in sorted(f, key=lambda x: (x["in"], x["where"])):
            print(f"  - [{x['in']}] {x['where']}: {x['kind']} ({x['fingerprint']})", file=out)
        print("\nIf one is real: rotate it at the provider first, then remove it (and from history if needed).", file=out)
    if not f and not env:
        print("No secrets found.", file=out)
    return 1 if (f or env) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", default=".", help="path to the git repository (default: here)")
    args = ap.parse_args(argv)
    try:
        git(args.repo, "rev-parse", "--git-dir")
    except (subprocess.CalledProcessError, FileNotFoundError):
        print(f"{args.repo} is not a git repository (or git is not installed).", file=sys.stderr)
        return 2
    return report(scan_repo(args.repo))


if __name__ == "__main__":
    sys.exit(main())
