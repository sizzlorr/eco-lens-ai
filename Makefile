.PHONY: up start down stop status logs dev-up dev-down verify-backend verify-frontend verify-docker build-arm64 migrate seed

up start:
	./scripts/portfolio-app.sh up

down stop:
	./scripts/portfolio-app.sh down

status:
	./scripts/portfolio-app.sh status

logs:
	./scripts/portfolio-app.sh logs

dev-up:
	./scripts/portfolio-app.sh dev-up

dev-down:
	./scripts/portfolio-app.sh dev-down

verify-backend:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && APP_ENV=test uv run pytest -v

verify-frontend:
	cd frontend && npm run lint && npm run typecheck && npm test && npm run build

verify-docker:
	bash -n scripts/portfolio-app.sh && docker compose config --quiet

build-arm64:
	docker buildx build --platform linux/arm64 -f backend/Dockerfile backend
	docker buildx build --platform linux/arm64 -f frontend/Dockerfile .

migrate:
	cd backend && uv run alembic upgrade head && uv run python -m app.agent.setup_checkpointer

seed:
	cd backend && uv run python -m app.db.seed
