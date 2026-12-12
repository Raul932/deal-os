# How the scaffold was generated

The scaffold in this repository was prepared before the 10:00 start and committed at the
start. It is generator output plus tooling, with no product code. These are the exact
commands, so anyone can reproduce it in about 15 minutes.

## 1. Backend (Dev 1)

```powershell
mkdir backend; cd backend
uv init --bare --name deal-os-backend --python 3.11
uv python pin 3.11
uv add fastapi "uvicorn[standard]"
uv add --dev ruff pyright pytest httpx2
```

Then add by hand:

- `app/__init__.py` (empty) and `app/main.py`: a FastAPI app with CORS for
  `http://localhost:3000` and `GET /health` returning `{"status": "ok"}`.
- `tests/test_health.py`: one test calling `/health` through `TestClient`.
- `scripts/dump_openapi.py`: writes `app.openapi()` to the path given as argument.
- In `pyproject.toml`: `[tool.ruff]` (line length 100, py311), `[tool.pyright]`
  (`typeCheckingMode = "strict"`, include `app`, `tests`, `scripts`), `[tool.pytest.ini_options]`
  (`pythonpath = ["."]`).
- `seed/`: copy `brands.csv`, `creators.csv`, `disclosure_terms.csv`.

`httpx2`, not `httpx`: the current Starlette test client is typed against `httpx2`, and
`pyright` strict fails with plain `httpx`.

## 2. Frontend (Dev 2)

```powershell
pnpm create next-app@latest frontend --ts --tailwind --eslint --app --import-alias "@/*" --use-pnpm --yes --disable-git --no-agent-feedback
cd frontend
pnpm dlx shadcn@latest init -d -y --no-monorepo
```

Then:

- In `package.json`, add the script `"typecheck": "next typegen && tsc --noEmit"`.
- In `eslint.config.mjs`, add `"lib/types.ts"` to `globalIgnores`.
- Create `frontend/CLAUDE.md` containing the single line `@AGENTS.md`.

## 3. Root tooling (either developer)

Written by hand: root `package.json` (scripts `dev`, `types`, `check`,
`data:push`, `data:pull`), `scripts/paths.mjs`, `scripts/dev-backend.mjs`,
`scripts/data.mjs`, `.env.example`, `.github/workflows/ci.yml`, `contracts/mocks/`.

```powershell
pnpm add -D concurrently openapi-typescript "typescript@~5.9.3"
pnpm types
pnpm check
```

`typescript` stays on 5.9 at the root: `openapi-typescript` 7 does not run on TypeScript 7.

## 4. Branch protection (needs GitHub Pro)

Already set on the repository: squash merging only, head branches deleted on merge.

Refused by GitHub on 12 December 2026 ("Upgrade to GitHub Pro or make this repository
public"): branch protection and auto-merge. Until that changes, the flow in `CLAUDE.md`
(`gh pr checks --watch`, then the review pipeline merges) and the `.githooks/pre-push` hook
stand in for them. Developer agents do not merge: the review pipeline reviews every PR and
merges it when its checks are green.

If the account moves to GitHub Pro (free with the Student Pack), or the repository becomes
public:

```powershell
gh repo edit Raul932/deal-os --enable-auto-merge
'{"required_status_checks":{"strict":false,"contexts":["backend","frontend","contract"]},"enforce_admins":true,"required_pull_request_reviews":{"required_approving_review_count":0},"restrictions":null}' | gh api -X PUT repos/Raul932/deal-os/branches/main/protection --input -
```

Developer agents still never merge: the review pipeline keeps reviewing and merging every PR.
