# Deploying the ALFA DISCOVERY demo to alfadiscovery.kz

Companion to `alfa_demo_runbook.md`, which covers running the demo locally.
This file covers the production host only.

## What is actually live (verified 2026-12-20)

> **Superseded on 2026-12-20, later the same day.** The apex now serves
> AlfaDiscovery: `https://alfadiscovery.kz/` is the Next.js app, the expert page
> is at `/discovery` (`/demo` redirects there), and `https://ai.alfadiscovery.kz`
> opens that page directly through a second tunnel route. Phytopharm was taken
> off the apex but not stopped - its containers still run, and the rollback in
> this document still applies. The survey below records the state before that
> change; everything in it about Phytopharm on the apex is now history, not a
> description of the live site.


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

**The Caddyfile running on the host has diverged from the one in git**, and the
divergence is deliberate. `git diff deploy/Caddyfile` on the host shows the
header comment rewritten and the routing inverted:

```
-# alfadiscovery.kz             -> AlfaDiscovery (Next.js web + FastAPI api), public.
-# phytopharm.alfadiscovery.kz  -> the sibling Phytopharm web stack.
+# alfadiscovery.kz, phytopharm.alfadiscovery.kz -> Phytopharm web stack (public).
+# 192.168.124.23 (LAN/VPN)                      -> AlfaDiscovery (Next.js web + FastAPI api).
```

So Phytopharm was promoted to the public apex on purpose and AlfaDiscovery was
demoted to LAN-only. The basic-auth gate is absent from both versions, so it was
removed earlier still. The live file is uncommitted and exists only on the host;
back it up before any branch operation.

### The host is shared

57 containers run there, belonging to `delegat-taskflow`, `zhan`,
`phytopharm-web`, `neuroguard`, `phoenix-demo` and others. The full
`alfadiscovery` stack (8 containers) is up and healthy, and
`alfadiscovery-caddy-1` owns host ports 80 and 443. Any blunt `docker compose
down`, or a careless edit to that Caddyfile, reaches other people's projects.

### Moving Phytopharm to a subdomain is blocked outside this repository

`phytopharm.alfadiscovery.kz` is already a site block in the live Caddyfile, but
it **does not resolve** — `nslookup` returns `Non-existent domain` and `curl`
cannot connect. There is no wildcard record either. Phytopharm is therefore
reachable only through the apex today.

The tunnel runs as `cloudflared tunnel --no-autoupdate run` with no `--config`
and no mounted config file, i.e. it is token-based, so its ingress rules live in
Cloudflare Zero Trust rather than on the host. Publishing the subdomain needs a
public-hostname mapping and DNS record added there. **Flipping the apex before
that exists takes Phytopharm off the internet entirely.**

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

Two things make the obvious procedure wrong. The host **cannot fetch from
GitHub** (`could not read Username for 'https://github.com'`), so the branch has
to be pushed to it over SSH. And `deploy/` does not exist on the demo branch, so
`git checkout` in the live work tree would **delete the live Caddyfile** that the
`caddy` service bind-mounts. Use a worktree instead, and build with the live
compose file:

```bash
# from the development machine
git push univer-gpu3:/home/admin/alfadiscovery feat/alfa-discovery-v1-demo

# on the host
cd /home/admin/alfadiscovery
cp deploy/Caddyfile /home/admin/Caddyfile.live.$(date +%Y%m%d-%H%M%S).bak
git worktree add -f /home/admin/alfadiscovery-demo feat/alfa-discovery-v1-demo
cp docker-compose.prod.yml /home/admin/alfadiscovery-demo/

cd /home/admin/alfadiscovery-demo
docker compose -p alfadiscovery -f docker-compose.prod.yml   --env-file /home/admin/alfadiscovery/.env.prod build api web

cd /home/admin/alfadiscovery
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d api web
```

Copying the live compose over the worktree's own copy is not cosmetic. The
demo branch's version sets
`NEXT_PUBLIC_API_BASE: ${PUBLIC_API_BASE:-http://192.168.124.23:8010}` — a
hard-coded LAN address, with `:-` so it also applies when the variable is
present but empty. Next.js inlines `NEXT_PUBLIC_*` into the browser bundle at
build time, so building with that file bakes a private IP into the public site.
The live file uses `${PUBLIC_API_BASE-}`, which yields an empty string and
relative `/v1/...` calls that Caddy path-routes.

`.env.prod` needs no demo entries. `docker-compose.prod.yml` does not pass any
`DEMO_*` variable to the `api` service, so the Pydantic defaults apply:
`DEMO_ALLOW_LIVE_INFERENCE` false, `STRUCTURAL_PROVIDER` `nim_cloud`, an empty
`NGC_API_KEY`, and `DEMO_DATA_DIR` at `/app/data/demo`. That is exactly the
intended posture — cache-only, with the one control that could let an anonymous
visitor spend the project's NIM quota switched off — and it avoids editing a
shared production env file.

With no Caddy change at all, the demo then answers at
`https://alfadiscovery.kz/discovery` (`/demo` redirects there). On
`ai.alfadiscovery.kz` the Caddyfile shows the same page at `/`.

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
3. **Where the demo should live.** Settled on 2026-12-20: `ai.alfadiscovery.kz`.
   `deploy/Caddyfile` rewrites `/` to `/discovery` for that host. The hostname
   also needs its own published application route in the Cloudflare Tunnel
   (`ai.alfadiscovery.kz` -> `http://caddy:80`); a DNS record alone gives a 404.

## Still true from the local runbook

The precomputed Boltz-2 cache is empty, so tab 3 shows its honest empty state
until someone runs `precompute_demo.py` with a real `NGC_API_KEY` and commits
the result. Deploying does not change that.
