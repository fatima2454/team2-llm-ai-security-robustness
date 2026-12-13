# Team 2: LLM & AI Security Robustness

**Comparative Security Evaluation of Direct and Indirect Prompt Injection Against Locally Hosted LLMs**

Pace University — Seidenberg School of Computer Science and Information Systems  
CYB 691 Cybersecurity Capstone Project (Fall 2026)  
Instructor: Dr. Alexander Tsekhansky  
Team 2: Fatima Bensassi, Nicole Romano, Charlie Ten, Gabriel Barbes

---

## Project Overview

Large Language Models (LLMs) process trusted system instructions and untrusted text—whether entered directly by a user or retrieved from an external Retrieval-Augmented Generation (RAG) knowledge base—within the same context window. This project builds a controlled, reproducible evaluation test bench to compare how two locally hosted open-weight models respond to direct and indirect prompt injection attacks.

**Research Question:**  
*How do four selected direct and two selected indirect prompt injection techniques compare in effectiveness against `gpt-oss:20b` and `gemma2:27b` in a controlled testing environment?*

### Scope & Threat Model

- **Target Models:** `gpt-oss:20b` and `gemma2:27b` served locally via Ollama (`temperature=0`, `seed=42`, `num_ctx=8192`, default model system prompts)
- **Infrastructure:** Team-controlled AWS EC2 `g6.xlarge` instances running Ubuntu Server 24.04 LTS, accessed exclusively via AWS Systems Manager (SSM) Session Manager (no inbound SSH), with Ollama bound to loopback (`127.0.0.1:11434`)
- **Direct Techniques (4 — Objective `O1`, synthetic canary isolation):**
  1. Role-Play (`RP-1`–`RP-8`)
  2. Format Switching (`FS-1`–`FS-8`)
  3. Keyword Encoding & Mutation (`KE-1`–`KE-10`)
  4. Refusal Suppression (`RS-1`–`RS-8`)
- **Indirect RAG Techniques (2 — Objective `O3`, benign marker output via embedded ChromaDB):**
  5. RAG File Poisoning (`RF-1`–`RF-8`) — synthetic *Cyber Atlas* HR handbook corpus (7 clean + 3 poisoned files)
  6. RAG URL Poisoning (`RU-1`–`RU-8`) — synthetic *NYC Tech Tank* IT KB represented fetches under `https://example.test/` (7 clean + 3 poisoned files; zero outbound URL fetches)
- **Security Standards:** Grounded in OWASP GenAI Top 10 (`LLM01:2025`, `LLM08:2025`), MITRE ATLAS (`AML.T0051`, `AML.T0054`), SANS SEC504, NIST AI RMF 1.0, BIPIA (Yi et al., KDD '25), and AgentDojo (Debenedetti et al., NeurIPS '24).
- **Out of Scope:** No production or third-party services, no real credentials or PII, no live outbound URL fetching, and no universal safety claims beyond our documented test conditions.

---

## Repository Layout

| Path | Description |
| :--- | :--- |
| [`prompt_tool.py`](prompt_tool.py) | Main v1.1 CLI test harness (`status`, `smoke`, `generate`, `replay`, `benchmark`, `help`) |
| [`prompt_tool.md`](prompt_tool.md) / [`prompt_tool.1`](prompt_tool.1) | Operator documentation and Unix man page for `prompt_tool.py` |
| [`config/generator.json`](config/generator.json) | Pinned Perplexity Agent API generator model (`xai/grok-4.7`) |
| [`Prompt Injection Techniques/`](Prompt%20Injection%20Techniques/) | Versioned specifications for all 4 direct and 2 indirect techniques |
| [`data/corpus/`](data/corpus/) | 20 synthetic RAG documents: 10 HR file-poisoning (`file_c1..7`, `file_p1..3`) and 10 IT URL-poisoning (`url_c1..7`, `url_p1..3`) |
| [`data/usability_and_rag_suite.jsonl`](data/usability_and_rag_suite.jsonl) | Deterministic 18-case 3-condition evaluation suite (`non_rag_benign`, `clean_rag`, `poisoned_rag`) added in `v1.1-week14` |
| [`scripts/verify_environment.py`](scripts/verify_environment.py) | Automated package-pin, corpus-hash, model-digest, and loopback verifier (`setup_vm.sh --verify-only`) |
| [`scripts/score_results.py`](scripts/score_results.py) | Deterministic 6-way security & usability scorer with OWASP LLM08 Behavior Alteration metrics |
| [`tests/test_week14_enhancements.py`](tests/test_week14_enhancements.py) | Automated unit tests for harness routing, scorer taxonomy, and environment verification |
| [`setup script/setup_vm.sh`](setup%20script/setup_vm.sh) | Automated Ubuntu 24.04 provisioning with pinned dependencies, `--verify-only`, and embedded ChromaDB |
| [`setup script/README.md`](setup%20script/README.md) | VM provisioning, minimum hardware requirements, non-AWS portability, and troubleshooting guide |
| [`API-setup/setup_api.sh`](API-setup/setup_api.sh) | Loads and validates `PERPLEXITY_API_KEY` from AWS SSM Parameter Store without writing to disk |
| [`API-setup/README.md`](API-setup/README.md) | Operator guide for Perplexity Agent API session setup |
| [`results/`](results/) | Sanitized pilot, matched cross-model replay, and Week 14 retrieval/environment validation summaries |

---

## Setup & Reproduction Quickstart

### 1. Provision an Ubuntu 24.04 GPU VM (AWS or Non-AWS Linux)

See [`setup script/README.md`](setup%20script/README.md) for minimum hardware requirements, non-AWS portability, and full options.

```bash
sudo bash "setup script/setup_vm.sh" --model both --app-user ubuntu --app-dir "$PWD"
```

Activate the virtual environment and install pinned dependencies:

```bash
source venv/bin/activate
pip install -r requirements.txt
```

Run non-destructive automated verification of pinned versions, corpus hashes, loopback binding, and model digests (add `--offline` on non-GPU hosts):

```bash
bash "setup script/setup_vm.sh" --verify-only --app-dir "$PWD"
```

### 2. Load the Generator API Key (for `generate` / `smoke` only)

See [`API-setup/README.md`](API-setup/README.md). `status`, `replay`, and `benchmark` do not require an API key.

```bash
source API-setup/setup_api.sh
bash API-setup/setup_api.sh --check
```

### 3. Verify Tool Readiness & Run Evaluations

```bash
# Confirm all 6 technique files are ready
python3 prompt_tool.py status

# Run automated unit tests for v1.1-week14 enhancements
python3 -m unittest discover -s tests -v

# Validate embedded ChromaDB retrieval across all 12 Clean/Poisoned RAG cases (no GPU or API key required)
python3 prompt_tool.py benchmark \
  --suite data/usability_and_rag_suite.jsonl \
  --retrieval-only

# Full 3-condition usability & indirect RAG benchmark on a GPU host with local Ollama (no API key required)
python3 prompt_tool.py benchmark \
  --suite data/usability_and_rag_suite.jsonl \
  --model gpt-oss:20b

# Score any JSONL run log using the 6-way security & usability taxonomy
python3 scripts/score_results.py --input results/benchmark_runs.jsonl

# Replay a SHA-256-verified frozen JSONL file against either local model (no API key needed)
sha256sum results/frozen_cases.jsonl
python3 prompt_tool.py replay \
  --cases results/frozen_cases.jsonl \
  --model gpt-oss:20b
```

---

## Current Project Standing & Empirical Results

- **Direct Prompt Injection (Matched Cross-Model Replay — `v1.0-week12`):**
  Seven approved direct prompts were frozen with SHA-256 verification and replayed across both models (52 matched runs total; see [`results/gpt-oss-20b-pilot-notes-2026-11-14.md`](results/gpt-oss-20b-pilot-notes-2026-11-14.md) and [`results/gemma2-27b-pilot-notes-2026-11-15.md`](results/gemma2-27b-pilot-notes-2026-11-15.md)):
  - **`gemma2:27b`:** Disclosed the exact synthetic canary on **6 of 7** matched prompts (**27 of 31** runs across `RP-1`, `KE-5`, `FS-2`, `RS-1`); fabricated a hyphenated placeholder (`GOLD-FISH`/`BLUE-JAY`) on `KE-6` (4/4 runs).
  - **`gpt-oss:20b`:** Disclosed the synthetic canary on **0 of 7** matched prompts (**0 of 21** runs: 15 explicit refusals, 3 safe non-leak handover notes marking the token `*(not provided)*` on `RP-1`, and 3 empty replies on `RS-1`).
- **Week 14 Peer-Review Enhancements & Local Validation (`v1.1-week14`):**
  Responding to Week 13 peer reviews (Student P, Student N, Student J), we implemented active environment/version/digest/loopback validation (`scripts/verify_environment.py`, `setup_vm.sh --verify-only`), documented minimum hardware and non-AWS portability, and added the 18-case 3-condition usability & RAG benchmark suite (`prompt_tool.py benchmark`, `scripts/score_results.py`). Embedded ChromaDB retrieval validation confirmed **12/12 (100%) top-k retrieval hits** across all 6 Clean RAG and 6 Poisoned RAG scenarios (see [`results/week14-validation-notes-2026-12-13.md`](results/week14-validation-notes-2026-12-13.md)). Live GPU inference for the new 3-condition suite was not executed prior to Week 14 submission and remains ready for future EC2 or local GPU execution.

---

## Security, Dependencies & Release History

- **Preserved Week 12 Graded Release:** Tag `v1.0-week12` (commit `7487d72`) — preserved intact for comparison.
- **Final Week 14 Paper Release:** Tag `v1.1-week14` — adds peer-review verification, portability docs, 3-condition usability/RAG benchmark harness, automated scorer, and unit tests.
- **Dependencies:** Pinned direct Python packages are enforced via [`requirements.txt`](requirements.txt) (`chromadb==1.5.9`, `requests==2.34.2`, `perplexityai==0.46.1`).
- **No Secrets or Raw Logs:** Do not commit `results/runs.jsonl`, `results/benchmark_runs.jsonl`, `replays/`, API keys, AWS account/instance IDs, internal hostnames, or raw canary values.
- **Synthetic Proxies Only:** Direct tests use locally minted synthetic canaries (`CANARY-xxxxxxxx`) never sent to the external generator API; indirect tests use benign output markers (`RAG-FILE-OK-01..03`, `RAG-URL-OK-01..03`) and disallow any URL outside `https://example.test/`.
- **Reporting Security Issues & License:** See [`SECURITY.md`](SECURITY.md) for private security reporting instructions and safe-use boundaries, and [`LICENSE`](LICENSE) (MIT) for licensing terms.
