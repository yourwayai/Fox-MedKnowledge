.PHONY: help env up down logs ps web-install web-dev web-build web-test backend-test backend-lint

help:
	@echo "Fox-MedKnowledge targets:"
	@echo "  make env           - Copy .env.example to .env if missing"
	@echo "  make up            - Build and start Docker Compose stack"
	@echo "  make down          - Stop Docker Compose stack"
	@echo "  make logs          - Follow API and worker logs"
	@echo "  make ps            - Show service status"
	@echo "  make web-install   - Install frontend dependencies in apps/web"
	@echo "  make web-dev       - Run Vite dev server"
	@echo "  make web-build     - Type-check and build frontend"
	@echo "  make web-test      - Run frontend test suite"
	@echo "  make backend-test  - Run pytest in backend"
	@echo "  make backend-lint  - Run ruff check in backend"

env:
	@if [ ! -f .env ]; then cp .env.example .env && echo "Created .env from .env.example (please replace placeholder secrets)"; else echo ".env already exists"; fi

up: env
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker

ps:
	docker compose ps

web-install:
	cd apps/web && npm install

web-dev:
	cd apps/web && npm run dev

web-build:
	cd apps/web && npm run build

web-test:
	cd apps/web && npm test

backend-test:
	cd backend && pytest

backend-lint:
	cd backend && ruff check app tests
