set -a
. ./.env
DATABASE_URL="postgresql://postgres:@/postgres?host=$PWD/.local/pg"
: "${OPENAI_API_KEY:?export OPENAI_API_KEY first}"
set +a
export PATH="$PWD/.venv/bin:$PATH"
