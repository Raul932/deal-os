# Deal OS

Two-Sided Deal OS, built at Hackstage.ai (Brand Partnerships challenge), 12–13 December 2026.

One commercial console for an entertainment group. A brand brief becomes a priced,
conflict-checked offer; a script becomes sponsor slots; a rival's campaign becomes a
ready counter-pitch.

## Start

Windows, PowerShell, from the repo root:

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1 -Lane backend -Name <you>   # or -Lane frontend
pnpm dev
```

Then, in a second terminal, create the database and the demo organization:

```powershell
cd backend; uv run python -m scripts.seed_org
```

This creates `data/deal_os.db` and the demo organization, and prints the ID to send as
`X-Org-Id`. It is safe to run again.

- Backend: http://localhost:8000/health
- Frontend: http://localhost:3000

Fill in `.env` (created from `.env.example`) before calling any external API.

## Where things are

- `docs/plan/`: the implementation plan, feature structure and prep pack.
- `CLAUDE.md`: commands, lanes, task flow and rules, for humans and agents alike.
- `backend/`: FastAPI app (Dev 1). `frontend/`: Next.js console (Dev 2).
- `contracts/`: the API contract (`openapi.json`, generated) and mock fixtures.

## Prepared before the 10:00 start

The first commit holds what was prepared before the start and committed at the start:
tooling and generator boilerplate only (`create-next-app`, `shadcn init`, `uv init`, a
`/health` endpoint, CI, setup and helper scripts), the plan documents and seed CSVs. No
product code. `docs/regenerate-scaffold.md` lists the exact commands. Everything after the
first commit was written during the event.
