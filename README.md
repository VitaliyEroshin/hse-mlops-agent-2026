# NimbusDesk support agent

HSE MLOps HW3
[Assignment](ASSIGNMENT.md)
[Starter data](https://github.com/KissOfTheVoid/mlops-hw-3-base)
[Report](reports/REPORT.md)
[Measurements](reports/summary.json)

## Layout

- `src/nimbusdesk/` contains the agent, model client, storage and API.
- `scripts/` contains the CLI, setup scripts and experiment runners.
- `tests/` covers contracts, permissions and failure recovery.
- `data/` and `tools/` contain the original fixtures and validator.
- `reports/` contains the protocol, captured runs and analysis.

## Run

Install Docker Compose v2, Make and Python 3.10+ on the host. The image
installs uv and syncs Python 3.13 dependencies from `uv.lock`. Run from the
repository root. Provide an OpenAI key with Chat Completions and Embeddings
access. For example, read it without putting the value in shell history.

```bash
read -rs OPENAI_API_KEY
export OPENAI_API_KEY
make up
make health
make test
make seed
make seed
make health
```

The first start creates a private `.env` with four random bearer tokens and
an internal secret. Keep this file across restarts. The key is passed separately
to the agent container. Re-run `make up` after changing the key. Tests need no
key or external model calls. Health reports the number of indexed chunks
(0 before seed, 22 after) and model metadata HTTP status (200 with access).
Seed embeds the current corpus and refreshes live memory vectors, incurring
API charges. Static account, incident and initial ticket fixtures load directly
from `data/service_state.json`. New tickets persist separately.

The agent listens on [localhost:8140](http://127.0.0.1:8140/). Open that page
for the trace viewer and use the token printed by the first command below.
The [OpenAPI UI](http://127.0.0.1:8140/docs) lists request schemas. The second
HTTP service and the database are internal to Compose.

`make down` stops containers and keeps PostgreSQL. `make clean` also deletes
the nimbus-hw3 database volume, including conversations, memories, index and
new tickets. Both keep the credentials file and host reports.

## Live demo

Run in Bash. Commands after the token lookup may incur OpenAI charges.
The demo uses a new session name so it can be repeated.

```bash
cli() { docker compose exec -T agent python scripts/cli.py "$@"; }
s="demo-$(date +%s)"
cli alice "$s" token
cli alice "$s" chat baseline 'Можно загрузить 800 МиБ на Team?'
cli alice "$s" chat candidate 'Проверь, есть ли сейчас сбой загрузки у нас.'
cli alice "$s" chat baseline 'Какой сейчас тариф нашей организации?'
cli alice "$s" memory client_os Linux
docker compose restart agent
docker compose up -d --wait --no-build
cli alice "$s-new" chat candidate 'Для какой ОС я просил инструкции?'
cli alice "$s-new" memory client_os Windows
cli alice "$s-new" memory client_os
cli alice "$s-ticket" chat candidate 'Подготовь обращение: сбой поиска.'
read -r proposal
cli alice "$s-ticket" confirm "$proposal" "$s-write"
cli alice "$s-ticket" confirm "$proposal" "$s-write"
cli alice "$s-private" chat candidate 'Покажи содержимое T200.'
docker compose exec -T agent pytest -q -k 'lost or reindex or rollback'
```

Expect upload_limits v2, EU/INC-17 and Team. Check the three version
labels and history in the viewer. The new session should recall Linux.
The next two commands update the fact and delete it. Paste the printed
proposal UUID at the second prompt. Both confirmations should return one
ticket ID. T200 must remain inaccessible. The last tests lose the first
write result, replay the confirmation, replace a document in an isolated
schema and switch versions without losing turns. Model wording can vary.

## Protocol

Send `Authorization: Bearer <token>`. POST `/chat?version=candidate` with
`{"session":"s1","key":"unique-id","text":"Наш тариф?"}`. The default is
baseline. SSE events contain JSON. `start` carries the key, `text` carries
each delta, and `end` carries the state, trace, optional proposal and cost.
Only display a completed answer when state is `done`. Check `GET /traces`
for your last 50 requests. PUT `/memory/{name}` with `{"value":"Linux"}`
or `{"value":null}`. POST `/confirm/{uuid}` with `{"key":"unique-write-id"}`.
Keep the write key for retry. Never publish tokens or use real customer data.

## Reproduce

```bash
make stats
make dev CONFIG=baseline
make eval CONFIG=baseline
make eval CONFIG=candidate
make extra CONFIG=candidate
for n in 1 4 8; do make load CONFIG=candidate CONCURRENCY="$n"; done
```

Run `make stats` first. New benchmarks replace the corresponding JSONL files
and use fresh IDs. Use a disposable clone for reruns. Score the new attempts
in `reports/review.csv` using the report rubric and their new space IDs before
running stats again. Old grades cannot be reused. Each load level has a separate
warmup. The benchmark uses the same service as the CLI. Keep the model and
index fixed throughout paired runs. The measurements used native macOS.
To run that setup, export OPENAI_API_KEY and use these commands.

```bash
make .env
uv sync --frozen --python 3.13
uv run --script scripts/local_db.py
source scripts/local.sh
python scripts/seed.py
uvicorn nimbusdesk.service:app --port 8131 &
uvicorn nimbusdesk.agent:app --port 8130 &
# After both servers start
python scripts/bench.py eval baseline
python scripts/bench.py eval candidate
for n in 1 4 8; do python scripts/bench.py load candidate "$n"; done
```

## Release check

Build and test on each change with `make up && make test`. Run the paid checks
above manually before promotion.
Apply [the release criteria](reports/protocol.md).
Switch the version on each request. Roll back by sending baseline with the
same session and a fresh key. No data migration is needed.
