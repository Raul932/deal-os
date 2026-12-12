# Deal OS

Two-Sided Deal OS: one commercial console for an entertainment group, built in 24 hours at
Hackstage.ai by two developers and their Claude Code agents. Three engines (Inbound Deal
Room, Market Radar, Production monetization) share one data core.

Your developer and lane are in `CLAUDE.local.md`. If that file is missing, ask who you are
working for before changing anything.

## Where the plan lives

Read the section for your task, not the whole file.

- `docs/plan/implementation-plan.md`: what to build, hour by hour, with gates, API contract,
  schemas, severity rules and acceptance criteria. This is the source of truth for tasks.
- `docs/plan/feature-structure.md`: what the product does and the data model.
- `docs/plan/prep-pack.md`: research, model choice, demo scripts, test briefs, prompt drafts.
- `docs/superpowers/specs/2026-12-12-repo-setup-design.md`: why the repo works this way.

`docs/regenerate-scaffold.md` records how the scaffold was generated.

## Stack

- Backend: Python 3.11 with `uv`, FastAPI, Pydantic v2, LangGraph, SQLite, ChromaDB.
  Checks: `ruff`, `pyright` (strict), `pytest`.
- Frontend: Next.js 16 (App Router), TypeScript strict, Tailwind 4, shadcn/ui, `pnpm`.
  Read `frontend/AGENTS.md` before writing frontend code: this Next.js is newer than your
  training data.

## Commands (run from the repo root)

| Command | Does |
|---|---|
| `pnpm dev` | Backend on http://localhost:8000 and frontend on http://localhost:3000 |
| `pnpm check` | Everything CI runs. CI runs it on every PR: do not run it locally |
| `pnpm check:be` / `pnpm check:fe` | One side only, full test suite included: not locally either |
| `pnpm types` | Regenerates `contracts/openapi.json` and `frontend/lib/types.ts` |
| `pnpm data:push` / `pnpm data:pull` | Shares `data/` between laptops through a GitHub Release |

- Python always runs through `uv run` from `backend/`. Never call `python` or `pip`
  directly: on Windows a bare `python` can be the Microsoft Store stub.
- Add packages with `uv add <pkg>` in `backend/` or `pnpm add <pkg>` in `frontend/`.

## Lanes

- Dev 1 owns `backend/`. Dev 2 owns `frontend/`.
- Shared files, edited only after the developer has told the other developer:
  `contracts/`, `backend/app/models/schemas.py`, `.env.example`, root `package.json`,
  `CLAUDE.md`, `.claude/`, `.github/`.
- Lockfiles: only the owner of a folder changes its lockfile. Root, `backend/` and
  `frontend/` are three separate installs; there is no pnpm workspace.
- Generated files (`contracts/openapi.json`, `frontend/lib/types.ts`) are never hand-edited
  and are exempt from the lane rule. Whoever changes a Pydantic response model runs
  `pnpm types` and commits the result in the same PR. CI fails if they are stale.

## Issues and planning

- Every issue MUST have an `## Acceptance criteria` section: checkboxes, each one testable
  by a command, a test or a result you can see on real data. New issues use the template
  in `.github/ISSUE_TEMPLATE/task.md`.
- No work starts on an issue without acceptance criteria. If an issue has none, write them
  into the issue (`gh issue edit`) and get the developer's OK before planning.
- Every issue is planned in Claude Code plan mode before any code is written:
  1. `superpowers:brainstorming` settles the approach against the acceptance criteria.
     Its design goes in `docs/superpowers/specs/YYYY-MM-DD-<issue#>-<slug>-design.md`.
  2. `superpowers:writing-plans` turns it into the implementation plan in
     `docs/superpowers/plans/YYYY-MM-DD-<issue#>-<slug>.md`, with each step traced to the
     acceptance criteria it satisfies.
  3. The developer approves the plan when leaving plan mode. Only then does the build start.
- The spec and the plan are committed in the issue's PR. If the work changes the plan,
  update the plan file in the same PR.

## Task flow

1. Pick an open issue assigned to your developer: `gh issue list --assignee "@me"`.
2. Start from fresh `main`: `git switch main && git pull`, then
   `git switch -c be/<issue#>-slug` (backend) or `fe/<issue#>-slug` (frontend).
3. Check the acceptance criteria and plan the issue (see Issues and planning).
4. Build it. Tick the issue's checklist and acceptance criteria as they pass. Run only
   the checks the change needs (Rules, "No full test runs").
5. `gh pr create` with "Closes #N" in the body and the acceptance criteria ticked in the
   PR template.
6. Report the PR link and stop. Your work on that PR ends when it is open. The review
   pipeline does everything after that: the review, its fixes, red CI, merge conflicts,
   bringing `main` into the branch, and the merge, once all three checks (`backend`,
   `frontend`, `contract`) are green.
7. Next task: go to step 2. If the next task needs the open PR's code, branch from the open
   branch. The pipeline sorts out the overlap once the first PR has merged.

The repository is private on GitHub Free, so GitHub enforces neither branch protection nor
auto-merge. The rules below, the review pipeline and the `pre-push` hook in `.githooks/`
stand in for them (`docs/regenerate-scaffold.md`, section 4).

## Rules

- No code reviews by agents: no reviewer subagents, no `/code-review`, no final
  whole-branch review from a skill (superpowers included). The repository's automatic
  review pipeline reviews every PR. Verify with the tests the change needs, then open the
  PR.
- No full test runs locally: they take too long. Never run `pnpm check`, `pnpm check:be`,
  `pnpm check:fe`, a bare `uv run pytest`, a bare `pnpm --dir frontend test` or
  `next build`. Run only what covers the change:
  - Backend, from `backend/`: `uv run pytest tests/<file>.py -q` (add `-k <name>` for one
    test), and `uv run ruff check`, `uv run ruff format --check` and `uv run pyright` on
    the files you touched.
  - Frontend: `pnpm --dir frontend test <path>` and `pnpm --dir frontend exec eslint` on
    the files you touched, plus `pnpm --dir frontend typecheck`.
  - `pnpm types` still runs when a Pydantic response model changes (see Lanes).

  CI runs the full suite on every PR, and the review pipeline fixes what it finds. This
  holds for subagents too, and it overrides any skill, plan or spec that asks for a full
  run.
- An agent never deals with conflicts. It does its work, opens the PR and stops. Never
  merge or rebase `main` into a branch, never resolve a merge conflict, never watch or fix
  CI on an open PR (no `gh pr checks --watch`), never answer review findings. All of that
  belongs to the review pipeline, even when a skill, plan or spec says otherwise.
- Agents never merge a PR: no `gh pr merge`, not even with every check green. Every PR is
  reviewed by the review pipeline, and the pipeline merges it. Never push to `main`
  directly. Never force-push. Never bypass the hook with `--no-verify`.
- One agent per working tree. A second agent for the same developer gets its own
  `git worktree`; `.env` and `data/` are read from the main checkout automatically.
- Contract first: response shapes live in `backend/app/models/schemas.py` and fixtures in
  `contracts/mocks/`. The frontend never waits on the backend.
- Every external call (APIs, LLMs, Apify) is cached to disk under `data/cache/`, keyed by a
  hash of the request.
- Every LLM call returns Pydantic-validated JSON, with one retry on validation failure.
- No LLM arithmetic: every euro figure comes from `backend/app/services/pricing.py`. The frontend may only use its tested mirror `frontend/lib/pricing.ts` for the live slider preview; both files and both tests must change together.
- Never present mock data as live. A feature is done when its check passes on real data.
- Secrets live in `.env` only. Never commit keys, never print them.
- Ingestion runs from the laptops, never from a cloud server: YouTube blocks transcripts
  from cloud IPs.
