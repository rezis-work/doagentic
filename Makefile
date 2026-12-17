.PHONY: db-up db-down api web sync-types dev-install

db-up:
	docker-compose up -d postgres

db-down:
	docker-compose down

dev-install:
	cd apps/api && uv sync
	cd apps/web && pnpm install

api:
	cd apps/api && uv run uvicorn app.main:app --reload --port 8000

web:
	cd apps/web && pnpm dev

sync-types:
	cd apps/api && uv run python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))" > /tmp/do-agentic-openapi.json
	cd apps/web && pnpm exec openapi-typescript /tmp/do-agentic-openapi.json -o src/api/schema.d.ts
