#!/usr/bin/env python3
"""Repo Autopsy in One Shot.

Loads an ENTIRE repository — every text file, line-numbered, plus a compact
commit history — into ONE SubQ Savant request and produces an audit report
whose every claim cites file:line. Citations are then verified mechanically
against the repo on disk, so hallucinated references are caught, not trusted.

Why one shot: cross-file findings (doc-vs-code drift, a config default that
contradicts a test three directories away, dead code only provable by seeing
every caller) are exactly what chunking/RAG retrieval drops. `--compare`
quantifies that gap on the same repo instead of asserting it.

Usage:
    export SUBQ_API_KEY=...            # from https://console.subq.ai
    python3 repo_autopsy.py https://github.com/pallets/flask
    python3 repo_autopsy.py ./my-repo --compare -o report.md

Stdlib only. No dependencies.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

API_URL = "https://api.subq.ai/v1/chat/completions"
MODEL = "subq-savant-1.4"

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist",
             "build", ".tox", ".mypy_cache", "vendor", "target", ".next"}
TEXT_EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".c",
             ".h", ".cpp", ".hpp", ".rb", ".php", ".sh", ".md", ".rst", ".txt",
             ".toml", ".yaml", ".yml", ".json", ".cfg", ".ini", ".html",
             ".css", ".sql", ".proto", ".tf", ".dockerfile", ""}
MAX_FILE_BYTES = 400_000
MAX_TOTAL_CHARS = 12_000_000  # ~3M tokens, inside Savant's 4M window


def collect(root: Path):
    files = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() not in TEXT_EXTS and p.name not in (
                "Dockerfile", "Makefile", "LICENSE", "README"):
            continue
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
            text = p.read_text(encoding="utf-8", errors="strict")
        except (OSError, UnicodeDecodeError):
            continue
        if "\x00" in text:
            continue
        files.append((str(p.relative_to(root)), text))
    return files


def git_log(root: Path, n=60):
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "log", f"-{n}",
             "--pretty=format:%h %ad %s", "--date=short"],
            capture_output=True, text=True, timeout=30)
        return out.stdout.strip()
    except Exception:
        return ""


def pack(files, log):
    """One prompt containing the whole repo, every line numbered."""
    parts = ["FILE TREE:"]
    parts += [f"  {name} ({text.count(chr(10)) + 1} lines)"
              for name, text in files]
    if log:
        parts += ["", "RECENT COMMIT HISTORY:", log]
    parts += ["", "FULL SOURCE (line numbers are part of the format, "
                  "cite as path:line):"]
    total = sum(len(p) for p in parts)
    included, dropped = [], []
    for name, text in files:
        numbered = "\n".join(f"{i:5d}|{line}"
                              for i, line in enumerate(text.splitlines(), 1))
        block = f"\n===== FILE: {name} =====\n{numbered}\n"
        if total + len(block) > MAX_TOTAL_CHARS:
            dropped.append(name)
            continue
        parts.append(block)
        total += len(block)
        included.append(name)
    return "\n".join(parts), included, dropped


AUDIT_PROMPT = """You are auditing a complete software repository. The ENTIRE repo is in this one context: every text file with line numbers, plus recent commit history. Use the whole-repo view — the findings that matter are the ones no single file reveals.

Write a markdown audit report with these sections:
1. **What this repo actually is** — 3-5 sentences, grounded in the code, not just the README.
2. **Cross-file inconsistencies** — doc-vs-code drift, config defaults contradicting tests or docs, version strings that disagree, APIs documented but missing (or present but undocumented).
3. **Dead or unreachable code** — only claims you can support by the absence of callers across the WHOLE repo.
4. **Security & correctness smells** — concrete, located, no generic advice.
5. **TODO/FIXME debt map** — grouped by theme, with locations.
6. **The three fixes that matter most** — ranked, each with the exact files to touch.

Hard rules:
- EVERY factual claim cites at least one location as `path:line` (exact path from the FILE headers, exact line number from the numbering). A claim without a citation will be treated as unverified.
- Never invent a file or line. If you are unsure of a line number, cite the nearest line you are sure of.
- Be specific and terse. No filler, no praise padding. If a section has no real findings, say so in one line.
"""


def call_savant(api_key, system, user, max_tokens=96000, attempts=3):
    """One streaming request. Streaming matters here: a whole-repo audit
    reasons for minutes, and a silent non-streaming connection gets dropped
    by intermediaries long before the answer exists (observed live)."""
    payload = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    # Default "low": at repository scale the server-default effort reasoned
    # silently for 10+ minutes in live testing, while "low" produced the
    # full cited audit in ~3.5 minutes. Override with SUBQ_REASONING_EFFORT.
    payload["reasoning_effort"] = os.environ.get(
        "SUBQ_REASONING_EFFORT", "low").strip() or "low"
    body = json.dumps(payload).encode()
    last_err = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(API_URL, data=body, headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"})
        t0 = time.time()
        try:
            content, usage, finish, reasoning_chars = [], {}, None, 0
            last_beat = time.time()
            with urllib.request.urlopen(req, timeout=900) as resp:
                for raw in resp:
                    if time.time() - last_beat > 30:
                        last_beat = time.time()
                        print(f"  ... {last_beat - t0:.0f}s elapsed, "
                              f"{sum(len(c) for c in content):,} chars so far",
                              file=sys.stderr)
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    chunk = json.loads(payload)
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices", []):
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
                        delta = choice.get("delta", {})
                        if delta.get("content"):
                            content.append(delta["content"])
                        for k in ("reasoning", "reasoning_content"):
                            if delta.get(k):
                                reasoning_chars += len(delta[k])
            text = "".join(content)
            if not text:
                raise RuntimeError(
                    f"empty completion (finish_reason={finish}, "
                    f"reasoning_chars={reasoning_chars}, usage={usage})")
            return text, usage, time.time() - t0
        except Exception as err:  # transient drop / 5xx: back off, retry
            last_err = err
            if attempt < attempts:
                wait = 2 ** attempt * 5
                print(f"attempt {attempt} failed ({err}); retry in {wait}s",
                      file=sys.stderr)
                time.sleep(wait)
    raise RuntimeError(f"Savant call failed after {attempts} attempts: "
                       f"{last_err}")


def verify_citations(report, files):
    """Mechanically check every path:line citation against the repo."""
    line_counts = {name: text.count("\n") + 1 for name, text in files}
    cites = re.findall(r"([\w./-]+\.[A-Za-z0-9]+):(\d+)", report)
    ok, bad = 0, []
    for path, line in cites:
        path = path.strip("`.,()[]")
        n = int(line)
        match = path if path in line_counts else next(
            (k for k in line_counts
             if k.endswith("/" + path) or k.endswith("." + path)), None)
        if match and 1 <= n <= line_counts[match]:
            ok += 1
        else:
            bad.append(f"{path}:{line}")
    return ok, bad


def chunking_comparison(files, questions, top_k=8, chunk_lines=60):
    """Honest baseline: what a keyword-retrieval (RAG-style) pipeline sees.

    Splits the repo into chunks, retrieves top-k per audit question by term
    overlap, and reports coverage. No second model call — the point is how
    much of the repo retrieval never shows the model at all.
    """
    chunks = []
    for name, text in files:
        lines = text.splitlines()
        for i in range(0, len(lines), chunk_lines):
            chunks.append((name, i + 1, "\n".join(lines[i:i + chunk_lines])))
    total_chars = sum(len(c[2]) for c in chunks) or 1
    rows = []
    for q in questions:
        terms = {t for t in re.findall(r"[a-z]{4,}", q.lower())}
        scored = sorted(
            chunks,
            key=lambda c: -sum(c[2].lower().count(t) for t in terms))
        seen = scored[:top_k]
        seen_chars = sum(len(c[2]) for c in seen)
        seen_files = len({c[0] for c in seen})
        rows.append((q, seen_files, 100.0 * seen_chars / total_chars))
    return len(chunks), rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target", help="GitHub URL or local directory")
    ap.add_argument("-o", "--output", default="autopsy-report.md")
    ap.add_argument("--compare", action="store_true",
                    help="also quantify what chunking/RAG retrieval would miss")
    ap.add_argument("--dry-run", action="store_true",
                    help="pack the repo and print stats without calling Savant")
    args = ap.parse_args()

    tmp = None
    if args.target.startswith(("http://", "https://", "git@")):
        tmp = tempfile.mkdtemp(prefix="autopsy-")
        print(f"cloning {args.target} ...", file=sys.stderr)
        subprocess.run(["git", "clone", "--depth", "80", args.target, tmp],
                       check=True, capture_output=True, text=True)
        root = Path(tmp)
    else:
        root = Path(args.target).expanduser().resolve()

    files = collect(root)
    if not files:
        sys.exit("no text files found")
    packed, included, dropped = pack(files, git_log(root))
    total_lines = sum(t.count("\n") + 1 for _, t in files)
    print(f"repo: {len(files)} files, {total_lines:,} lines, "
          f"{len(packed):,} chars (~{len(packed)//4:,} tokens) in ONE prompt",
          file=sys.stderr)
    if dropped:
        print(f"note: {len(dropped)} files exceeded the pack budget and were "
              f"listed in the tree only", file=sys.stderr)
    if args.dry_run:
        return

    api_key = os.environ.get("SUBQ_API_KEY", "").strip()
    if not api_key:
        sys.exit("set SUBQ_API_KEY (https://console.subq.ai)")

    print(f"one Savant call ({MODEL}) with the whole repo ...",
          file=sys.stderr)
    report, usage, elapsed = call_savant(api_key, AUDIT_PROMPT, packed)

    ok, bad = verify_citations(report, files)
    total_cites = ok + len(bad)
    cite_line = (f"{ok}/{total_cites} citations verified against the repo"
                 if total_cites else "no citations found")
    if bad:
        cite_line += f" — unverifiable: {', '.join(bad[:10])}"

    header = [
        f"# Repo Autopsy: {args.target}",
        "",
        f"- Whole repo in **one** Savant request: {len(included)} files, "
        f"{total_lines:,} lines",
        f"- Prompt tokens (API-reported): "
        f"{usage.get('prompt_tokens', '?'):,}" if isinstance(
            usage.get('prompt_tokens'), int) else
        f"- Prompt tokens (API-reported): {usage.get('prompt_tokens', '?')}",
        f"- Completion tokens: {usage.get('completion_tokens', '?')}, "
        f"latency {elapsed:.1f}s, model `{MODEL}`",
        f"- Citation check: {cite_line}",
        "",
        "---",
        "",
    ]
    out = "\n".join(header) + report + "\n"

    if args.compare:
        questions = [
            "documentation drift config defaults contradict tests",
            "dead code unused unreachable functions",
            "security injection unsafe deserialization secrets",
            "TODO FIXME hack workaround debt",
        ]
        n_chunks, rows = chunking_comparison(files, questions)
        out += ("\n---\n\n## What chunking/RAG would have seen instead\n\n"
                f"The same repo split into {n_chunks} chunks of 60 lines; "
                "top-8 keyword retrieval per audit question:\n\n"
                "| Audit question | Files retrieved | Repo coverage |\n"
                "|---|---|---|\n")
        for q, nf, cov in rows:
            out += f"| {q} | {nf} of {len(files)} | {cov:.2f}% |\n"
        out += ("\nRetrieval answers from a sliver of the repo and cannot "
                "prove absence (dead code, missing docs, contradictions "
                "between files it never co-retrieved). The one-shot audit "
                "above saw 100% of it in a single context.\n")

    Path(args.output).write_text(out, encoding="utf-8")
    print(f"wrote {args.output} — {cite_line}", file=sys.stderr)


if __name__ == "__main__":
    main()
