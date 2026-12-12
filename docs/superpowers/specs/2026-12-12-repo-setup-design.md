# Repo setup for Two-Sided Deal OS — design

Date: 2026-12-12 · Event: Hackstage.ai, Brand Partnerships challenge · Build starts 10:00

## Intent

Two developers, both on Windows, both driving Claude Code agents for 24 hours. The repo must
let them start building at 10:00 with zero setup minutes, and must stop the two humans and
their agents from colliding. Product scope, stack and phases come from the three plan docs
(prep pack, feature structure, implementation plan); this design only covers the base.

Timebox: repo setup is agent work and ends at 09:00. The demo story and creator handles from
the prep pack are human work in the same window and matter more.

## Goals

- `git clone` + one setup command + one dev command gives a running backend and frontend on
  either laptop.
- `main` always builds; nobody (human or agent) can push broken code to it.
- Every task is visible: who owns it, which files it touches, when it is done.
- Every Claude session knows the project, the conventions and its owner's lane.
- Indexed data produced on one laptop can be loaded on the other.

## Non-goals

- No product code before 10:00: no Pydantic schemas, endpoints, mocks, pipelines or screens.
  Those are Phase 0 work at 10:00, as the implementation plan says.
- No deploy pipeline. The demo runs from a laptop (YouTube blocks transcripts from cloud IPs).

## Anti-goals

- A process that costs more time than it saves (Jira, formal reviews, long-lived branches).
- Pre-built product code that could get the team disqualified in front of the jury.

## Open question (blocks the scaffold, ask before 09:00)

The implementation plan says "no code before the event" and "empty Git repo", and puts
scaffolding in Phase 0. The prep pack's organiser questions do not cover boilerplate. Ask:
**may the repo contain generator boilerplate (create-next-app, shadcn init, `uv init`, a
`/health` endpoint, CI config) committed before the start?**

Until the answer arrives, the scaffold sits on a `prep/scaffold` branch with an open PR, and
`main` holds only docs and process files (`CLAUDE.md`, `.gitattributes`, `.gitignore`,
`docs/`).

- Yes: merge the PR, then switch on branch protection.
- No, or no answer by 10:00: close the PR and rerun the generators at 10:00. The exact
  commands are listed in `CLAUDE.md`, and Phase 0 already budgets this hour.

## Approaches considered

Collaboration:

| Option | Trade-off | Picked |
|---|---|---|
| A. Everyone pushes to `main`, folder ownership | Fastest, but `main` breaks when someone is tired | No |
| B-lite. Short task branches, PR with auto-merge after CI, protected `main` | ~1–2 min per task, `main` always builds | **Yes** |
| C. One long-lived branch per person, merge at gates | Painful merges at every gate | No |

Task tracking: **GitHub Issues + milestones** (picked) over Jira (extra login and
integration for both agents, no link to branches), a `TASKS.md` file (itself a conflict
source) and a Project board (needs the `project` token scope the current `gh` login lacks,
and adds nothing agents use over `gh issue list --milestone`).

Backend language: **Python** (picked) over Rust. The backend is glue around slow external
calls, so Rust's speed buys nothing; LangGraph, youtube-transcript-api, PyMuPDF, Pillow and
Pydantic have no Rust equivalent worth betting 24 hours on; Rust builds would push CI past
the 1–2 minutes this flow depends on. The compiler's benefit is recovered with a strict type
checker in CI (see CI below).

## Decided

- Before 10:00, boilerplate only, in one commit labelled as prepared before the start, held
  on `prep/scaffold` until the organisers answer (see Open question).
- Ownership: Dev 1 owns `backend/`, Dev 2 owns `frontend/`. Shared files (edit only after
  telling the other): `contracts/`, `backend/app/models/schemas.py`, `.env.example`, root
  `package.json`, `CLAUDE.md`, `.claude/`, `.github/`. Generated files are exempt from the
  lane rule (see Contract sync).
- Flow: issue assigned → branch `be/<issue#>-slug` or `fe/<issue#>-slug` → PR with
  "Closes #N" → `gh pr merge --auto --squash` → merges when CI passes.
- Next task after a squash merge: wait for the merge, then `git switch main && git pull`
  and branch from there. If you cannot wait, branch from the open branch and, once it has
  merged, run `git rebase --onto origin/main <old-branch>`.
- Agents: shared `CLAUDE.md` (stack, commands, rules, lanes); personal `CLAUDE.local.md`
  (gitignored) naming who you are and your lane.

## My calls (correct any)

### Repo and docs

- Repo: private `deal-os` on GitHub under Raul932, friend added as collaborator. Make it
  public at submission if the organisers require it.
- Local folder `D:\Hackstage\deal-os`; the original PDFs and CSVs stay where they are. CSVs
  are copied to `backend/seed/`.
- Plan docs go to `docs/plan/` as **Markdown exports, not PDFs**. Claude's Read tool cannot
  open PDFs on these laptops (no poppler), and `pdftotext` mangles the tables and Romanian
  diacritics.

### Stack and commands

- Backend: Python 3.11 pinned with `uv` (`.python-version`, `pyproject.toml`, `uv.lock`),
  FastAPI with only `/health`, `ruff` + `pyright` (strict) + `pytest`.
- Frontend: Next.js (App Router, TypeScript strict, Tailwind) + shadcn/ui init, `pnpm`.
- No `make` on Windows: a root `package.json` with `concurrently` gives `pnpm dev` (both
  apps), `pnpm types` (see Contract sync), `pnpm check` (what CI runs), `pnpm data:push` and
  `pnpm data:pull` (see Data snapshots).
- No pnpm workspace. The root and `frontend/` are separate installs with separate
  lockfiles; root scripts call `pnpm --dir frontend ...`. A workspace would mean one shared
  root lockfile, which breaks the rule below.
- Lockfiles: only the owner of a folder changes its lockfile.
- `.gitattributes` forces LF line endings, so Windows does not mark whole files changed.
- `.env.example` lists every key the plan needs; `.env` is gitignored.

### Setup script

- `setup.ps1`: checks and installs git, uv, Node 20+, pnpm and FFmpeg (winget), then
  installs dependencies. It is safe to run twice.
- Python comes from `uv python install 3.11`, not winget. On Windows a bare `python` can be
  the Microsoft Store stub, so every script and every `CLAUDE.md` command uses `uv run`.
- After any winget install the script refreshes `PATH` in the current session, or stops and
  tells the user to reopen the terminal and run it again.
- Both laptops use the same Node major, pinned in `.nvmrc`.

### Contract sync

- `pnpm types` dumps OpenAPI from the FastAPI app object (no running server) to
  `contracts/openapi.json`, then generates `frontend/lib/types.ts` from it. Both files are
  committed and never hand-edited.
- Whoever changes `schemas.py` runs `pnpm types` and commits the result in the same PR, even
  though one generated file lives in the other lane.
- CI regenerates both files and fails if they differ from what is committed.

### Data snapshots

- `data/` (db, chroma, cache, media) is gitignored, as in the plan.
- `pnpm data:push` zips the db, chroma, cache, contact sheets, frames and previews (raw MP4s
  excluded) and uploads the zip as an asset on a `data-snapshot` GitHub Release;
  `pnpm data:pull` downloads and unpacks it. Dev 1 pushes at every gate from G1 on, so
  Dev 2's laptop and the backup demo laptop hold real data without spending API quota twice.

### CI and branch protection

- CI (GitHub Actions, ~1–2 min): backend ruff + pyright + pytest; frontend lint, typecheck,
  build; contract drift check.
- No workflow-level path filters: a required check that never runs blocks merging forever.
  Every required job runs on every PR.
- Branch protection on `main`, switched on once the scaffold is on `main`: required CI,
  squash only, auto-merge on, delete merged branches. "Require branches to be up to date"
  stays off, so one merge does not force a rebase of every open PR.
- On a private repo, branch protection **and auto-merge** both need GitHub Pro (free with
  the Student Pack). **GitHub refused both on 12 December: the account is on Free.** The
  flow in use is therefore `gh pr checks --watch`, then `gh pr merge --squash`; `CLAUDE.md`
  forbids merging a red PR, and a `pre-push` hook in `.githooks/` (switched on by
  `setup.ps1`) blocks direct pushes to `main` on each laptop. Upgrading to Pro restores the
  original flow in two commands (`docs/regenerate-scaffold.md`, section 4).

### Agents

- One agent per working tree. A developer running several agents at once gives each its own
  `git worktree`; `.env` and the data directory are read from absolute paths so every
  worktree sees the same keys and data.
- `.claude/settings.json` is committed with an allowlist for `git`, `gh`, `pnpm` and `uv`
  commands, so agents do not stall on permission prompts overnight.

### Issues

- One issue per hour-block per lane in the implementation plan's Phases 0–6 (about 35), not
  one per bullet. Each holds the block's bullets as a checklist and lists the files it
  touches.
- Labels `backend`, `frontend` or `both`; milestones G0, G1, G2, Draft, G3, G4, G5, G6;
  assigned to Dev 1 or Dev 2.
- Phase 3–5 issues are expected to change at the 15-minute re-plan after the draft review.

## Done when

- A fresh clone on the second laptop, then `setup.ps1`, then `pnpm dev`, serves `/health`
  and the frontend home page (once the scaffold is on `main`).
- `pnpm check` passes on both laptops.
- A deliberately red PR is blocked from merging; a green PR merges without a human click (or
  through the fallback flow if GitHub refuses protection).
- A new Claude session in each clone states its owner's lane without being told.
- `pnpm data:push` on one laptop followed by `pnpm data:pull` on the other moves a test
  file.

## Left to the builder

Exact versions of packages, CI caching details, wording of issues.
