# `do.` — Agentic-as-a-Service (GaaS) Todo

Not SaaS CRUD forms. Not a chat sidebar. Drop a raw intent, link, or screenshot — a stateful **LangGraph** agent recalls your preferences from **pgvector**, searches the live web (**Tavily** with automatic zero-key **DuckDuckGo (`ddgs`)** fallback), pauses (`interrupt()`) with **Morphing Decision Cards** (`Choice`, `Draft`, `Plan`, `Confirm`), executes multi-step **Living Missions**, and delivers full-canvas **Outcome Dossiers** with real executable action buttons (`Shop`, `Google Maps`, `Flights`, `Mail`, `.ics Calendar`).

## Architecture

- **`apps/web`** — React (Vite) + TypeScript + Tailwind CSS + Motion → **Vercel**
- **`apps/api`** — FastAPI + LangGraph (`AsyncPostgresSaver` + `interrupt()`) + Pydantic v2 + SSE + `uv` → **Fly.io**
- **Database & Vector Memory** — Postgres + `pgvector` (single DB for goals, LangGraph checkpoints, and semantic preference memory)
- **Object Storage** — Tigris S3-compatible storage on Fly.io (automatic local disk fallback in dev)

## Quick Start (Local)

```bash
# 1. Start local Postgres + pgvector (port 5455)
make db-up

# 2. Install backend & frontend dependencies
make dev-install

# 3. Copy env templates & add OPENAI_API_KEY + TAVILY_API_KEY in apps/api/.env
cp apps/api/.env.example apps/api/.env

# 4. Run API (terminal 1) and Web (terminal 2)
make api
make web
```

Open **http://localhost:5173**!

Whenever you change Pydantic schemas in `apps/api/app/schemas/models.py`, regenerate frontend TypeScript types in 1 command:

```bash
make sync-types
```

## Production Deploy (Fly.io + Tigris + Vercel)

### 1. Backend + Postgres (`pgvector`) + Tigris on Fly.io

```bash
cd apps/api

# Launch app (uses apps/api/fly.toml and Dockerfile)
fly launch --no-deploy

# Create & attach Postgres (pgvector enabled automatically on startup)
fly postgres create --name do-agentic-db
fly postgres attach do-agentic-db

# Create & attach Tigris S3 bucket (auto-injects AWS_ENDPOINT_URL_S3, BUCKET_NAME, keys)
fly storage create

# Set secrets
fly secrets set \
  OPENAI_API_KEY="sk-..." \
  TAVILY_API_KEY="tvly-..." \
  AUTH_SECRET_KEY="$(openssl rand -hex 32)" \
  BOG_CLIENT_ID="your-bog-client-id" \
  BOG_CLIENT_SECRET="your-bog-client-secret" \
  PUBLIC_API_URL="https://do-agentic-api.fly.dev" \
  PUBLIC_WEB_URL="https://your-vercel-app.vercel.app" \
  CORS_ORIGINS="https://your-vercel-app.vercel.app"

# Deploy
fly deploy
```

### 2. Frontend on Vercel

1. Import this monorepo in Vercel and set **Root Directory** to `apps/web`.
2. Set Environment Variables:
   - `VITE_API_URL=https://do-agentic-api.fly.dev`
   - `VITE_API_SECRET_TOKEN=...` *(if set on Fly.io)*
3. Deploy — `apps/web/vercel.json` handles SPA rewrites automatically.
