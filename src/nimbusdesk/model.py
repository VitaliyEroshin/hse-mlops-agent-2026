import asyncio
import json
import time

import httpx

from nimbusdesk.core import LimitExceeded, api, auth, cfg, elapsed


async def embed(client, texts, trace):
    start = time.monotonic()
    r = await client.post(
        api + "/embeddings",
        headers=auth,
        json=dict(model=cfg["embedding"], input=texts, dimensions=512),
    )
    data = r.raise_for_status().json()
    n = data["usage"]["total_tokens"]
    trace.append(
        dict(
            name="embed",
            model=cfg["embedding"],
            tokens=n,
            usd=n * 0.02 / 1e6,
            seconds=elapsed(start),
        )
    )
    return [str(d["embedding"]) for d in data["data"]]


def record_usage(span, usage):
    prompt = usage["prompt_tokens"]
    output = usage["completion_tokens"]
    cached = usage.get("prompt_tokens_details", {}).get("cached_tokens", 0)
    cost = 0.4 * (prompt - cached) + 0.1 * cached + 1.6 * output
    span.update(input=prompt, output=output, cached=cached, usd=cost / 1e6)


async def read_tokens(response, span, start):
    span["http"] = response.status_code
    response.raise_for_status()
    finish = None
    async for line in response.aiter_lines():
        if line == "data: [DONE]":
            if finish == "length":
                raise LimitExceeded("output limit")
            if finish != "stop" or span["first"] is None:
                raise ValueError("incomplete")
            span["state"] = "ok"
            return
        if not line.startswith("data: "):
            continue

        data = json.loads(line[6:])
        if data.get("usage"):
            record_usage(span, data["usage"])
        for choice in data["choices"]:
            finish = choice.get("finish_reason")
            token = choice["delta"].get("content")
            if not token:
                continue
            if token.strip() and span["first"] is None:
                span["first"] = elapsed(start)
            yield token
    raise httpx.ReadError("truncated")


async def generate(client, stage, messages, trace):
    params = dict(
        model=cfg["model"],
        temperature=cfg["temperature"],
        max_tokens=cfg["output_tokens"],
        stream=True,
        stream_options={"include_usage": True},
    )
    if stage == "planner":
        params["response_format"] = {"type": "json_object"}
    if sum(len(m["content"]) for m in messages) > cfg["input_chars"]:
        raise LimitExceeded("input limit")
    for attempt in range(cfg["attempts"]):
        start = time.monotonic()
        span: dict = dict(
            name=stage,
            params=params,
            prompt=cfg["prompt_version"],
            attempt=attempt,
            state="interrupted",
            first=None,
            usd=None,
        )
        trace.append(span)
        try:
            async with client.stream(
                "POST",
                api + "/chat/completions",
                headers=auth,
                json={**params, "messages": messages},
            ) as response:
                async for token in read_tokens(response, span, start):
                    yield token
                return
        except httpx.HTTPError as e:
            span["state"] = type(e).__name__
            code = span.get("http", 0)
            if (
                span["first"] is not None
                or attempt + 1 == cfg["attempts"]
                or (400 <= code < 500 and code != 429)
            ):
                raise
            await asyncio.sleep(0.25)
        finally:
            span["seconds"] = elapsed(start)
