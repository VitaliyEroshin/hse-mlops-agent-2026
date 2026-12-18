.DEFAULT_GOAL := up
CONFIG ?= baseline
CONCURRENCY ?= 4
RUN = docker compose exec -T agent
.PHONY: up health seed test eval load down clean extra dev stats
.env:
	umask 077 && python3 scripts/init.py
up: .env
	docker compose build agent
	docker compose up -d --wait --no-build
health:
	$(RUN) python scripts/health.py
seed:
	$(RUN) python scripts/seed.py
test:
	$(RUN) python tools/validate_data.py
	$(RUN) ruff format --check
	$(RUN) ruff check
	$(RUN) ty check
	$(RUN) pytest -q
eval dev:
	$(RUN) python scripts/bench.py $@ $(CONFIG)
load:
	$(RUN) python scripts/bench.py load $(CONFIG) $(CONCURRENCY)
extra:
	$(RUN) python scripts/extra.py $(CONFIG)
stats:
	$(RUN) python scripts/score.py
down:
	docker compose down
clean:
	docker compose down --volumes
