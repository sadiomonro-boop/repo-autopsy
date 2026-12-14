# Repo Autopsy in One Shot

**Audit an entire repository in a single long-context request — no chunking,
no retrieval, no blind spots.**

Point it at a repo. It packs *every* text file (line-numbered), the file
tree, and recent commit history into **one** [SubQ Savant](https://subq.ai)
request and returns an audit report where every claim cites `file:line`.
Citations are then verified mechanically against the repo on disk, so a
hallucinated reference is caught and flagged instead of trusted.

```bash
export SUBQ_API_KEY=...        # from https://console.subq.ai
python3 repo_autopsy.py https://github.com/pallets/flask --compare -o report.md
```

Stdlib-only Python 3. No dependencies, no vector database, no index to build
or keep fresh.

## Why one shot instead of RAG?

The findings that matter in an audit are cross-file by nature:

- **Doc-vs-code drift** — a README promise contradicted by a default three
  directories away.
- **Dead code** — only provable by the *absence* of callers across the whole
  repo. Retrieval can show you code; it can never prove nothing calls it.
- **Config/test contradictions** — a default in `config.py`, a test asserting
  the opposite, docs describing a third behavior.
- **TODO debt by theme** — scattered markers only form a pattern when seen
  together.

A chunking/RAG pipeline retrieves a sliver of the repo per question and
answers from that. `--compare` measures the gap honestly on the same repo:
it splits the repo into 60-line chunks, runs top-8 keyword retrieval per
audit question, and reports what fraction of the repo the model would ever
have seen. On Flask (225 files, 397,015 prompt tokens), retrieval coverage
per question measured 1.41–1.53% of the repo; the one-shot audit saw 100%
in a single context, and all 77 of its `file:line` citations verified.
See [`examples/flask-autopsy.md`](examples/flask-autopsy.md) for the real
report and the measured comparison table.

## How it uses Savant

Savant's 4M-token context is the core of the design, not an add-on:

1. **Pack** — every text file is line-numbered and concatenated with the
   file tree and `git log` into a single prompt (budget-capped at ~3M
   tokens; anything over budget is listed in the tree and reported, never
   silently dropped).
2. **One call** — a single Chat Completions request to `subq-savant-1.4`
   via `https://api.subq.ai/v1`, with an audit prompt that demands a
   `path:line` citation for every factual claim.
3. **Verify** — every citation in the reply is checked against the actual
   files and line counts. The report header states how many verified;
   unverifiable citations are listed by name.

A short-context model cannot do step 2 at repository scale, and a retrieval
pipeline cannot do the absence-proving reasoning the audit depends on. That
is the whole point.

## Example

Real output, generated live against `pallets/flask`:
[`examples/flask-autopsy.md`](examples/flask-autopsy.md) — 225 files,
34,829 lines, one request, with the citation-verification result and the
chunking comparison in the report itself.

## Usage

```
python3 repo_autopsy.py <github-url-or-local-dir> [-o report.md] [--compare] [--dry-run]
```

- `--compare` — append the measured chunking/RAG coverage table.
- `--dry-run` — pack the repo and print file/line/token stats, no API call.

## Honest limits

- Repos over ~3M tokens of text get tree-listed overflow (reported in the
  output, not hidden). Savant's window is 4M; the pack budget leaves room
  for reasoning and the report.
- Citation verification proves a cited line *exists*, not that the claim
  about it is correct. It kills invented references, which is the most
  common failure mode — read the report like a senior reviewer's notes,
  not an oracle.
- Binary files, vendored trees, and build output are skipped by design.

## License

MIT. Built by Sadio Crypto for the SubQ Contextmaxxing competition
(Best Coding Application).
