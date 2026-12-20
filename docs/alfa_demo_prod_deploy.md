# Deploying the ALFA DISCOVERY demo to alfadiscovery.kz

Companion to `alfa_demo_runbook.md`, which covers running the demo locally.
This file covers the production host only.

## What is actually live (verified 2026-12-20)

| Fact | How it was checked |
| --- | --- |
| `alfadiscovery.kz` resolves to Cloudflare edge IPs, not the origin | `nslookup`, `Server: cloudflare` response header |
| The origin is `192.168.124.23`, reached over a Cloudflare Tunnel | memory note + `deploy/Caddyfile` header comment |
| The site is **up** and returns 200 | `curl -o /dev/null -w %{http_code}` |
| The apex currently serves **Phytopharm**, a Vite app | `curl https://alfadiscovery.kz` returns `<title>Phytopharm</title>` |
| There is **no HTTP basic auth** on the apex | 200 with a full HTML body, no credentials sent |

The last two rows contradict both the stored deployment note (which records a
Caddy basic-auth gate, `admin` / a shared password) and `deploy/Caddyfile` on
the `deploy/alfadiscovery-kz` branch (which routes the apex to `web:3000`, the
Next.js app, and contains no basic auth at all).

**Conclusion: the Caddyfile running on the host has diverged from the one in
git.** Someone repointed the apex at Phytopharm and dropped the auth gate after
that branch was last pushed. Nothing in this repository tells you what the live
file now contains.

## Why this could not be deployed from the development machine

`ssh admin@192.168.124.23` times out, as does `192.168.124.26`. The dev machine
holds addresses on `192.168.1.0/24` and `26.0.0.0/8`; the lab subnet
`192.168.124.0/24` is not routable from either. `bestsrv` (89.218.178.215) is
reachable but cannot see the lab subnet either, so it is not usable as a jump
host.

The origin host itself is alive — it is serving tunnel traffic right now. Only
the SSH path from here is missing. Deploying therefore needs either the lab
network (on site or over its VPN) or someone with a shell on that host.

## The blocker this work fixed

`apps/api/Dockerfile` copied `apps/api` and `packages` but not `data/`. Both
`app/config.py` and `app/services/demo/fixtures.py` resolve `REPO_ROOT` to
`/app` inside the image, so the demo looks for its fixtures at
`/app/data/demo` — a path that did not exist in any built image. Every demo
route would have returned a 500 on `load_bundle`, while working perfectly in
local development, where the code reads the files straight from the work tree.

Fixed by adding `COPY data /app/data`. Verified as both necessary and
sufficient: `DEFAULT_DATA_DIR` is the only path in the demo code that leaves
`apps/api`, and the 64 fixture/API/MCP tests pass with `DEMO_DATA_DIR` pointed
at an isolated copy of `data/` holding only its 13 committed files.

This was found by reading the Dockerfile, not by building — Docker is not
running on the dev machine, and the `MCP_DOCKER` server failed to start, so
**the image has never actually been built with this change.** Build it once
before trusting the deploy.

## Deploying, once you have a shell on the host

The demo is not a separate stack. Its API routes live in the existing FastAPI
app and its page is a route in the existing Next.js app, so the existing
`docker-compose.prod.yml` already builds both; only `api` and `web` need to be
rebuilt.

```bash
cd /home/admin/alfadiscovery
cp deploy/Caddyfile /home/admin/Caddyfile.live.bak   # see the warning below
git fetch origin
git checkout feat/alfa-discovery-v1-demo
docker compose -f docker-compose.prod.yml --env-file .env.prod build api web
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d api web
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f api
```

Add to `.env.prod` before building:

```
DEMO_ALLOW_LIVE_INFERENCE=false
STRUCTURAL_PROVIDER=nim_cloud
NGC_API_KEY=
```

Leave `DEMO_ALLOW_LIVE_INFERENCE` false. The demo has no login, and that flag
is the one control that lets an anonymous visitor spend the project's free NIM
quota and write to the host's disk.

With no Caddy change at all, the demo then answers at
`https://alfadiscovery.kz/demo`.

## Warning: `docker compose up` can revert the live routing

`docker-compose.prod.yml` mounts the repository's own Caddyfile:

```yaml
    volumes:
      - ./deploy/Caddyfile:/etc/caddy/Caddyfile:ro
```

So bringing the `caddy` service up after a `git checkout` replaces whatever is
running with the git version — which serves the Next.js app at the apex and has
no basic auth. That would take Phytopharm off `alfadiscovery.kz` and, if the
live file still carries the auth gate, remove it.

The commands above deliberately name `api web` and leave `caddy` alone, so the
routing is untouched. Copy the live file out first anyway, because it is the
only copy of a config that exists nowhere in git.

## Three decisions that are not ours to make

1. **Phytopharm is on the apex.** "Put the demo there instead" means taking a
   working site down. Confirm that is intended, and whether Phytopharm should
   move to `phytopharm.alfadiscovery.kz` — already configured in
   `deploy/Caddyfile`, pointing at `phytopharm-web-frontend:80`.
2. **The apex is open to the world.** The auth gate recorded in the deployment
   note is gone. The demo is read-only and has no secrets in its payloads, but
   it is also not a public product. Decide whether the gate comes back before
   the apex changes hands.
3. **Where the demo should live.** `/demo` alongside the existing app needs no
   Caddy change. Making it the front page needs a redirect; prefer a temporary
   one, since browsers cache a 301 hard and it is awkward to undo:

   ```
   handle / {
   	redir /demo
   }
   ```

   placed in the `(alfadiscovery)` snippet above its catch-all `handle`.

## Still true from the local runbook

The precomputed Boltz-2 cache is empty, so tab 3 shows its honest empty state
until someone runs `precompute_demo.py` with a real `NGC_API_KEY` and commits
the result. Deploying does not change that.
