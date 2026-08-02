# IgniteLegends Onboarding — 9-Agent Claude Code Pipeline

A client submits a resume and a target job title. The system freezes a market standard from
live postings at top-paying employers, audits and scores the resume 0–100 against it, optimizes
without fabricating, validates the result through **three blind parallel lenses** (an
independent re-audit, a recruiter simulation, and a hiring-manager simulation) plus a
**deterministic compliance script**, reconciles everything into one QA verdict with a true
before/after score delta, and finally recommends tiered titles to apply for — with two human
gates and hard anti-fabrication rules throughout.

## Why 9 agents (mapping from the 12-agent concept list)

| Concept | Where it lives | Why |
|---|---|---|
| ATS Standards Research | `ats-standards-researcher` (scheduled) | Runs on a refresh window (default 30 days), not per candidate — writes versioned `knowledge/ats_standards.json`. Same standard for every candidate in a window; no per-run token burn, no drift. |
| Job Description Intelligence | `jd-intelligence` | Merged with keyword intelligence — one pass, one artifact. |
| Keyword Intelligence | `jd-intelligence` | Separating it just ships raw JD text across a handoff so another agent can count words in it. |
| Resume Auditor | `resume-auditor` | Pure evaluation now — consumes the frozen profile + standards; no research tools. |
| Recruiter Simulator | `recruiter-simulator` | The six-second-skim human lens. Blind. |
| Hiring Manager Simulator | `hiring-manager-simulator` | The credibility lens — probing questions + crumble-risk ratings. Blind. |
| Resume Optimizer | `resume-optimizer` | Unchanged role + mandatory deterministic pre-flight. |
| ATS Compliance Validator | `scripts/validate_docx.py` | Counting tables and scanning headers is code, not judgment. The optimizer self-checks and final-qa gates with the **same script**, so render and validation can never drift — and code can't hallucinate a pass. |
| Independent Re-Auditor | `independent-reauditor` | **Blind to conclusions, not to the instrument**: never sees the first audit or changelog, but scores on the same frozen rubric — otherwise the before/after delta compares two different rulers. |
| Role Recommendation | `role-recommender` | Merged with market intelligence — the research exists to drive the recommendation. |
| Market Intelligence | `role-recommender` | Demand, comp bands, employer + ATS-platform mix feed directly into the tiers. |
| Final Quality Assurance | `final-qa` | Load-bearing, not decorative: the only all-seeing agent. Closure mapping, score reconciliation, contradiction scan, verdict, rework packet. |

## Architecture
```
/onboard (orchestrator slash command)
  │ (only if stale) → ats-standards-researcher → knowledge/ats_standards.json (versioned)
  ▼
jd-intelligence ──► market_profile.json  (frozen goalpost + embedded rubric, written ONCE)
  ▼
resume-auditor  ──► audit.json  (before-score, stable finding IDs)
  ▼
resume-optimizer ──► resume.optimized.md / .docx / changelog.json  (pre-flight: validate_docx.py)
  ▼
┌────────────── parallel, BLIND to audit + changelog ──────────────┐
│  independent-reauditor (after-score)   recruiter-simulator        │
│                                        hiring-manager-simulator   │
└──────────────────────────────┬────────────────────────────────────┘
                               ▼
                         final-qa  (runs validate_docx.py gate · closure map ·
                                    score reconciliation · contradictions · VERDICT)
        NEEDS_REWORK ↺ back to optimizer (max 3 cycles)      PASS ▼
                                                        role-recommender ──► roles.json
```

## The independence design (read this once)
The independent re-auditor, recruiter simulator, and hiring-manager simulator never receive
`audit.json` or `changelog.json` — an auditor who knows what was flagged checks whether those
things were fixed; one who doesn't looks at everything. But **blindness applies to conclusions,
not the instrument**: all scorers use the same frozen `market_profile.json` rubric, so the
before/after delta is apples-to-apples. Because the blind lenses can't reference the original
finding IDs, **final-qa** maps their findings back semantically, reconciles both scores against
their own findings (a score that doesn't match its findings' arithmetic gets recomputed — the
reconciled number wins), and owns the single verdict. Quarantine is enforced twice: the
orchestrator controls what gets passed, and each blind agent is instructed to refuse the
off-limits files and report any `blindness_breach`.

## Requirements
- **python-docx** — for rendering and for `scripts/validate_docx.py`. Agents install it on
  first use (`pip show python-docx || pip install python-docx`); to pre-install:
  `pip install python-docx`.

## Setup
1. Drop the contents of this folder into your project root:
   ```
   your-project/
   ├── .claude/
   │   ├── agents/    ← all nine agent files
   │   └── commands/  ← onboard
   ├── knowledge/
   │   └── ats_standards.json   ← versioned standard (seeded v1, 8 platforms)
   └── scripts/
       └── validate_docx.py     ← deterministic compliance validator
   ```
   Agents reference `knowledge/…` and `scripts/…` relative to the project root — run Claude
   Code from the project root.
2. **Restart your Claude Code session** (agents load at session start).
3. Confirm: `/agents` should list all nine; `/help` should show `/onboard`.

## Run it
```
/onboard ./clients/jane-doe/resume.pdf "Senior Backend Engineer"
```
Optional at launch: `use conservative` / `use aggressive`, `pass threshold 90`,
`refresh standards`.

## Outputs (per candidate, in `onboarding/<candidate-slug>/`)
- `market_profile.json` — frozen goalpost: JD corpus (with per-posting ATS platform), weighted
  keywords + synonym maps, title variants, quantification themes, comp range, embedded rubric.
- `audit.json` — before-score + per-axis breakdown, findings with stable IDs, eight-platform
  verdicts.
- `resume.optimized.md` / `resume.optimized.docx` — the deliverables (docx is script-clean).
- `changelog.json` — every change keyed to the finding IDs it closes; pre-flight result.
- `independent_reaudit.json` — after-score + IR- findings + fabrication flags (no verdict).
- `recruiter_sim.json` / `hm_sim.json` — the human lenses (RS- / HM- findings).
- `qa_verdict.json` — reconciled score story, closure map, contradictions (QA-), compliance
  result (CV-), the verdict, and the rework packet.
- `roles.json` — BEST_FIT / SMALL_TWEAKS / BRIDGE tiers with fit scores, comp bands, boolean
  keywords, market snapshot, tweak lists.

Shared, cross-run: `knowledge/ats_standards.json` (versioned, changelog inside).

## Finding-ID prefixes
`GEN` generic ATS · `WD/GH/IC/OR/SF/SR/LV/AS` the eight platforms · `KW` keywords ·
`WB` weak bullets · `SEC` sections · `BP` best practices · `IR-*` independent re-audit ·
`RS` recruiter sim · `HM` hiring-manager sim · `CV` compliance script · `QA` contradictions.

## Cost & invocation profile
Happy path: **7 sub-agent calls** (jd-intel, audit, optimize, 3 lenses, final-qa) + 1
(role-recommender) — the standards researcher adds one only when the knowledge file is stale.
Each rework cycle adds ~3–5 (optimizer + independent-reauditor + final-qa + any failed
simulator). Worst case (3 full cycles): ~20.

## Tuning
- **Model routing.** All agents are `model: inherit`. The economical pattern: main session on
  Opus (orchestration + judgment), workers pinned to Sonnet (`model: sonnet` in each file, or
  `CLAUDE_CODE_SUBAGENT_MODEL` for all). If you keep one worker on the big model, make it the
  **hiring-manager-simulator** — it is pure judgment.
- **PASS threshold.** Default 85, embedded in `market_profile.rubric` by jd-intelligence and
  enforced by final-qa. Override at launch (`pass threshold 90`) or edit the default in
  `jd-intelligence.md`.
- **Rubric.** One source of truth: the constants block in `jd-intelligence.md` (copied into
  each run's `market_profile.json`). Both scorers read it from the profile — edit the one file
  and parity is automatic.
- **Platform coverage.** Lives in `knowledge/ats_standards.json` only — no more rulesets
  duplicated across agent prompts. Add/adjust platforms there (or let the researcher do it on
  refresh); keep `docx_rules` and `scripts/validate_docx.py` in step when formatting rules
  change.
- **Standards refresh window.** `refresh_after_days` in the knowledge file (default 30).
- **Tier threshold.** BEST_FIT's ≈80% weighted-coverage bar is in `role-recommender.md`.
- **Aggressiveness.** Default `balanced`; `conservative`/`aggressive` at launch. Aggressive
  never means inventing — inferred items are flagged `market-recommended` for confirmation.

## Guardrails (built in)
- Anti-fabrication is a hard rule in every agent; injected keywords are classed
  evidence-backed / market-recommended / unverified; silent (unlogged) changes are treated as
  fabrication vectors.
- One frozen goalpost per run; blind lenses stay blind; scores are computed and reconciled,
  never asserted; below-threshold = NEEDS_REWORK even with zero open findings.
- Unresolved crumble-risk claims block PASS until reworded or candidate-confirmed.
- Rework loop capped at 3 cycles; two human gates (inputs at start, sign-off before any
  application is placed).
