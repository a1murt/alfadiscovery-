# --------------------------------------------------------------------------
# Multi-stage build for apps/web (Next.js 15, pnpm workspace).
#
# Stage 1: install pnpm workspace deps using a lockfile-aware filter.
# Stage 2: build the app.
# Stage 3: copy only the standalone output + static assets to a slim runner.
#
# The build context is the *repo root* so we can see pnpm-lock.yaml and the
# packages/ workspace.
# --------------------------------------------------------------------------

ARG NODE_VERSION=20-alpine

# ---- deps -----------------------------------------------------------------
FROM node:${NODE_VERSION} AS deps
RUN corepack enable && corepack prepare pnpm@9.15.0 --activate
WORKDIR /repo

COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web/package.json apps/web/package.json
# Workspace siblings have to exist for pnpm install to succeed even when
# we filter to web — pnpm reads every package.json in the workspace graph.
COPY apps/api/pyproject.toml apps/api/pyproject.toml

RUN pnpm install --filter web... --frozen-lockfile

# ---- builder --------------------------------------------------------------
FROM node:${NODE_VERSION} AS builder
RUN corepack enable && corepack prepare pnpm@9.15.0 --activate
WORKDIR /repo

# Bake the API URL into the build so client-side fetches can reach the API
# directly rather than going through a Next.js rewrite (which only works in
# dev or when the web server has access to the api host).
ARG NEXT_PUBLIC_API_BASE
ENV NEXT_PUBLIC_API_BASE=${NEXT_PUBLIC_API_BASE}
# Public URL of the sibling Phytopharm web stack (plant -> ranked drug
# candidates). Embedded as an iframe on /phytopharm. Empty value disables
# the nav link instead of rendering a broken frame.
ARG NEXT_PUBLIC_PHYTOPHARM_URL=""
ENV NEXT_PUBLIC_PHYTOPHARM_URL=${NEXT_PUBLIC_PHYTOPHARM_URL}
ENV NEXT_TELEMETRY_DISABLED=1

COPY --from=deps /repo/node_modules ./node_modules
COPY --from=deps /repo/apps/web/node_modules ./apps/web/node_modules
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web ./apps/web

# Standalone output keeps the prod image lean (~150MB instead of ~500MB).
RUN pnpm --filter web build

# ---- runner ---------------------------------------------------------------
FROM node:${NODE_VERSION} AS runner
WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

RUN addgroup --system --gid 1001 nodejs && \
    adduser --system --uid 1001 nextjs

# Next.js standalone bundle includes the minimal node_modules subset needed
# at runtime, plus a small server.js. We still copy public/ and .next/static
# manually because standalone doesn't include them.
COPY --from=builder --chown=nextjs:nodejs /repo/apps/web/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /repo/apps/web/.next/static ./apps/web/.next/static

USER nextjs
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
