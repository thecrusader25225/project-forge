# Project Forge — Milestone 1

A local-first opportunity discovery engine that collects public developer pain points,
analyses them with a local Ollama model, groups related signals into candidate software
opportunities, and stores everything in SQLite.

**This is an opportunity-discovery MVP, not yet an autonomous coding/release factory.**
It does not create repositories, write applications, or publish releases in this milestone.

## 1. Requirements

- Ubuntu 22.04+ (other recent Linux distributions should work)
- Python 3.10+
- Internet access for public-source collection
- Ollama for local LLM analysis (optional; deterministic heuristic fallback is built in)

## 2. Install

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git

git clone <your-private-forge-repo-url> project-forge
cd project-forge

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"

cp .env.example .env
forge init
```

If you are starting from the downloaded source archive, extract it and `cd` into the extracted directory instead of cloning.

## 3. Configure local model

Install Ollama using its official Linux installation instructions:
https://ollama.com/download/linux

Then:

```bash
ollama pull qwen3:4b
ollama serve
```

In another terminal, ensure `.env` contains:

```dotenv
FORGE_OLLAMA_ENABLED=true
FORGE_OLLAMA_BASE_URL=http://localhost:11434
FORGE_OLLAMA_MODEL=qwen3:4b
```

If Ollama is unavailable, Forge falls back to deterministic keyword heuristics. This keeps collection usable, but heuristic analysis is less reliable and should not be treated as validated research.

## 4. Run one discovery cycle

```bash
source .venv/bin/activate
forge run
forge report
forge stats
```

Or run each stage separately:

```bash
forge collect
forge analyze --limit 100
forge report --limit 30
```

## 5. Run continuously

```bash
python -m forge.scheduler
```

The initial scheduler runs a cycle every six hours. Stop with `Ctrl+C`.

For a first test, prefer `forge run` before enabling continuous mode.

## 6. Sources

Edit `config/sources.yaml` to change:
- GitHub issue search queries
- Hacker News search queries
- RSS/Atom feeds

GitHub public search works without a token but has lower rate limits. To increase the limit, optionally set `GITHUB_TOKEN` in `.env`. A token is not required for the default workflow.

Be respectful of source rate limits and terms. The collector stores source URLs and short extracted text for local analysis; it does not mirror entire websites.

## 7. How scoring works

The initial score is a transparent heuristic based on:
- Number of linked signals (35 points)
- Diversity of source records (25 points)
- Reported pain level (20 points)
- Source evidence-strength label (20 points)

This is **not** a market-size estimate, proof of demand, or novelty score. Multiple signals can repeat the same underlying opinion. The score is only a prioritisation hint.

The initial clustering algorithm uses category plus lexical similarity. It is intentionally simple and will sometimes merge unrelated signals or split related ones. Review the evidence before treating an opportunity as real.

## 8. Database

SQLite database: `data/forge.db`

Tables:
- `sources`
- `signals`
- `opportunities`
- `opportunity_signals`
- `collection_runs`

The database is created automatically by `forge init` or any CLI command.

## 9. Tests

```bash
pytest
```

## 10. Current limitations

- Public-source discovery only; no private GitHub repository access.
- GitHub issue search and Hacker News search are query-driven, not exhaustive.
- RSS feed contents and availability can change.
- Ollama output is probabilistic and must be reviewed.
- Signals are sent to Ollama in batches of up to eight, with similar lexical content grouped first. This reduces model round trips; it is not semantic clustering.
- Qwen3 extended thinking is disabled for this structured classification task. Each completed batch is committed immediately and progress is printed.
- Missing/malformed batch results and request failures fall back to deterministic heuristics and are counted in `fallback_or_errors`; inspect these before trusting the output.
- The heuristic fallback is not an LLM substitute.
- Clustering is lexical, not a semantic knowledge graph.
- Competitor analysis and duplicate-project checks against your own portfolio are basic/not yet implemented.
- No coding agent, sandboxed project generation, Windows/Linux build pipeline, or GitHub repository publishing yet. Those are later milestones.

## 11. Safety

Do not place GitHub credentials or other secrets in source files. Keep `.env` private.
The discovery engine does not execute code from collected sources.
Do not automatically treat a generated opportunity as a validated business or engineering need.
