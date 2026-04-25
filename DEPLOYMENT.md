# dockbench — production deployment

This document is the step-by-step guide to ship dockbench V1 to a public URL.

The architecture has three pieces, each deployed separately:

| Component                | Hosting           | What runs there                                  |
| ------------------------ | ----------------- | ------------------------------------------------ |
| Frontend (`apps/web`)    | Vercel            | Next.js 15 (Edge runtime + Node functions)       |
| API + Arq worker (`apps/api`) | Fly.io       | FastAPI HTTP, Arq background worker              |
| GPU compute (`dock_worker/`)  | Modal        | DiffDock-L + GNINA on A10G                       |
| Postgres                 | Neon              | Managed Postgres 16                              |
| Redis                    | Upstash (or Fly Redis) | Arq queue, Pydantic-ish caching backplane   |
| Object storage           | Cloudflare R2     | Pose SDFs, exported reports                      |

You'll need accounts on: Vercel, Fly.io, Modal, Neon (or Supabase), Cloudflare (or any S3-compatible host), and Upstash (or use Fly's managed Redis).

---

## 0. Prerequisites

```bash
# CLIs
pnpm i -g vercel
curl -L https://fly.io/install.sh | sh
pip install modal
fly auth login
modal token new
vercel login
```

Clone the repo and install:

```bash
pnpm install
uv sync
```

---

## 1. Provision data services

### Postgres (Neon)

1. Create a new project on https://console.neon.tech.
2. Copy the **pooled** connection string (not the direct one — Arq workers will exhaust direct connections fast).
3. Convert the URL to async: replace `postgresql://` with `postgresql+asyncpg://`.

### Redis (Upstash)

1. Create a database at https://console.upstash.com.
2. Copy the connection string (`rediss://default:...@host:port`). Arq supports `rediss://` for TLS.

### Object storage (Cloudflare R2)

1. Create an R2 bucket called `dockbench-prod`.
2. Generate API tokens with read/write permissions to that bucket.
3. Note the endpoint: `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`.

---

## 2. Deploy the GPU worker (Modal)

The Modal app provides DiffDock-L + GNINA inference on A10G.

```bash
cd dock_worker
modal deploy worker.py
modal token new   # if you haven't already
```

Capture `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` from `~/.modal.toml` — you'll set them as secrets on Fly so the API/worker can dispatch jobs.

Verify with:

```bash
modal run dock_worker/test_local.py
```

---

## 3. Deploy the API + worker (Fly.io)

The API and the Arq worker share one image, two process groups (`api`, `worker`).

```bash
# From the repo root
fly launch --name dockbench-api --copy-config --no-deploy \
    --dockerfile apps/api/Dockerfile -c apps/api/fly.toml

# Set secrets
fly secrets set \
    DATABASE_URL='postgresql+asyncpg://USER:PASS@HOST/DB?sslmode=require' \
    REDIS_URL='rediss://default:PASS@HOST:PORT' \
    S3_ENDPOINT='https://ACCT.r2.cloudflarestorage.com' \
    S3_ACCESS_KEY='...' \
    S3_SECRET_KEY='...' \
    S3_BUCKET='dockbench-prod' \
    MODAL_TOKEN_ID='ak-...' \
    MODAL_TOKEN_SECRET='as-...' \
    CORS_ORIGINS='["https://dockbench.vercel.app"]' \
    -a dockbench-api

# Run alembic migrations one-off (machines run migrations themselves only on first boot)
fly ssh console -a dockbench-api -C 'alembic upgrade head'

# First real deploy
fly deploy -c apps/api/fly.toml --dockerfile apps/api/Dockerfile

# Confirm both processes are healthy
fly status -a dockbench-api
curl https://dockbench-api.fly.dev/health
```

Notes:

- `fly.toml` declares `api` (HTTP) and `worker` (Arq) as separate process groups.
  They share the same Docker image; the worker picks jobs off Redis.
- Auto-stop is enabled on the `api` process — Fly cold-starts the machine on
  request. Set `min_machines_running = 1` if cold starts are unacceptable.
- The worker process should always run; do **not** enable auto-stop on it.

---

## 4. Deploy the frontend (Vercel)

```bash
cd apps/web
vercel link    # link this folder to a new Vercel project named "dockbench"
vercel env add NEXT_PUBLIC_API_BASE production
# value: https://dockbench-api.fly.dev
vercel deploy --prod
```

The frontend talks to the API directly via `NEXT_PUBLIC_API_BASE`. The
`/api/*` rewrite in `next.config.ts` only kicks in for local dev when
`NEXT_PUBLIC_API_BASE` is unset.

If you'd rather hide the API behind your domain, drop `NEXT_PUBLIC_API_BASE`
and instead set `API_PROXY_TARGET` so the rewrite proxies through Vercel:

```bash
vercel env add API_PROXY_TARGET production
# value: https://dockbench-api.fly.dev
```

---

## 5. Smoke test the live deploy

```bash
# 1. API responds
curl https://dockbench-api.fly.dev/health
# {"status":"ok","version":"0.1.0"}

# 2. End-to-end target resolution
curl -X POST https://dockbench-api.fly.dev/v1/targets/search \
    -H 'content-type: application/json' \
    -d '{"query":"EGFR","limit":5}'

# 3. Open the frontend, search "EGFR", click through to a target,
#    select a structure, run a screen with max_compounds=10.
```

---

## 6. Production knobs to set later

- **CDN for receptor PDB**: the `/v1/screens/{id}/receptor.pdb` endpoint sends
  `Cache-Control: public, max-age=86400`. Front it with Cloudflare for cheap.
- **WAF / rate limiting**: in Cloudflare for the API, in Vercel for the web.
- **Logs**: pipe Fly logs to Logtail or Better Stack
  (`fly logs --json | logtail-cli ingest`).
- **Modal autoscaling**: tune `concurrency_limit` on `dock_batch` once you see
  real traffic — A10Gs are billed per-second.

---

## 7. Rollback

```bash
# Fly: roll back to the previous release
fly releases -a dockbench-api
fly deploy --image registry.fly.io/dockbench-api:deployment-<HASH>

# Vercel: promote a previous deploy from the dashboard, or
vercel rollback <deployment-url>
```

---

## 8. CI/CD (recommended next step)

Out of scope for V1 launch, but the moving parts are:

- GitHub Actions: on push to `main`, run `pnpm test` and `uv run pytest`,
  then `vercel deploy` and `fly deploy`.
- Add `flyctl` and `vercel` tokens to repo secrets.
- Skip Modal redeploy when only `apps/web/` changes.
