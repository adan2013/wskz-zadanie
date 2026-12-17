.PHONY: up basal qwen logs evaluate test down

up:
	docker compose up -d

basal:
	ROUTING_MODE=basal docker compose up -d

qwen:
	ROUTING_MODE=qwen docker compose up -d

logs:
	docker compose logs -f api

evaluate:
	docker compose up -d --no-recreate ollama
	REVISION=$(shell git describe --always --dirty 2>/dev/null || echo unknown) docker compose run --rm --build --no-deps evaluate

test:
	docker compose run --rm --build --no-deps test

down:
	docker compose down
