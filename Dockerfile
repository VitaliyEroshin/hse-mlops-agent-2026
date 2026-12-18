FROM python:3.13.5-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.12.5
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project
COPY src src
RUN uv sync --frozen
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY settings.toml schema.sql ./
COPY scripts scripts
COPY tests tests
COPY data data
COPY tools tools
