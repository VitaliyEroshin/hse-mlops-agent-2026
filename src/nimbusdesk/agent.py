import asyncio
import json
import time
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Header
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, StreamingResponse
from psycopg import Connection

from nimbusdesk import model, store, tools
from nimbusdesk.core import (
    LimitExceeded,
    api,
    auth,
    cfg,
    db,
    domain,
    elapsed,
    identify,
    one,
    revision,
    secret,
)
from nimbusdesk.schemas import Confirmation, Draft, Memory, Message, Plan

app = FastAPI()
User = Annotated[dict, Depends(identify)]
slots = asyncio.Semaphore(cfg["parallel"])
build = revision()


def client():
    return httpx.AsyncClient(timeout=cfg["timeout"])


async def connection():
    # Keep the session lock until the last SSE event or a disconnect.
    with db() as conn:
        yield conn


Database = Annotated[Connection[dict], Depends(connection)]


@app.put("/memory/{name}")
async def remember(
    name: Annotated[str, PathParam(pattern=r"^[\w-]{1,60}$")],
    body: Memory,
    user: User,
):
    trace = []
    vector = None
    if body.value is not None:
        async with client() as http:
            (vector,) = await model.embed(http, [body.value], trace)
    with db() as conn:
        row = store.save_fact(conn, user["owner"], name, body.value, vector)
    return {**row, "trace": trace}


@app.post("/confirm/{proposal}")
async def confirm(
    proposal: UUID,
    body: Confirmation,
    user: User,
    conn: Database,
    x_fault: str = Header(""),
    x_internal: str = Header(""),
):
    owner = user["owner"]
    row = store.confirm_proposal(conn, owner, proposal, body.key)
    lose_response = (
        x_fault == "lost"
        and x_internal == secret
        and not owner.startswith("live:")
        and row["confirmation"] is None
    )
    async with asyncio.timeout(cfg["deadline"]), client() as http:
        ticket, trace = await tools.create_ticket(
            http, user, proposal, row["draft"], lose_response
        )
    return dict(ticket=ticket, trace=trace, build=build)


async def load_context(conn, http, owner, message, trace):
    start = time.monotonic()
    history = store.history(conn, owner, message.session)
    trace.append(dict(name="history", rows=history, seconds=elapsed(start)))

    start = time.monotonic()
    memory = []
    query = "SELECT 1 FROM vectors WHERE owner = %s LIMIT 1"
    if conn.execute(query, (owner,)).fetchone():
        (vector,) = await model.embed(http, [message.text], trace)
        memory = store.recall(conn, owner, vector)
    trace.append(dict(name="memory", rows=memory, seconds=elapsed(start)))
    return history, memory


def messages(stage, context):
    system = cfg[stage]
    content = json.dumps(context, ensure_ascii=False)
    return [
        dict(role="system", content=system),
        dict(role="user", content=content),
    ]


async def plan_calls(http, context, trace):
    prompt = messages("planner", context)
    chunks = [s async for s in model.generate(http, "planner", prompt, trace)]
    plan = Plan.model_validate_json("".join(chunks))
    names = {call.name for call in plan.calls}
    if len(names) != len(plan.calls) or len(names) > cfg["tools"]:
        raise LimitExceeded("tool limit")
    return plan.calls


async def execute(conn, http, user, message, version, trace):
    history, memory = await load_context(
        conn, http, user["owner"], message, trace
    )
    context = dict(question=message.text, history=history)
    calls = await plan_calls(http, context, trace)
    results = {}
    draft = None
    for call in calls:
        start = time.monotonic()
        span = dict(name=call.name, arg=call.arg)
        trace.append(span)
        if call.name == "search_knowledge":
            query = f"{message.text} {call.arg}"
            result = await tools.knowledge(
                conn, http, user, query, cfg[version]["k"], span, trace
            )
        elif call.name == "propose":
            description = message.text.split(":", 1)[-1].strip()
            draft = Draft(
                service_id=call.arg, description=description or message.text
            )
            result = draft.model_dump()
        else:
            result = await tools.read_service(http, user, call, span)
        results[call.name] = result
        span.update(result=result, seconds=elapsed(start))

    if draft:
        yield f"Черновик ({draft.service_id}): {draft.description}"
        yield " Обращение не отправлено. Требуется отдельное подтверждение."
        yield draft
        return

    context.update(results=results, tenant=user["tenant_id"], memory=memory)
    prompt = messages("answer", context)
    while (
        history and sum(len(m["content"]) for m in prompt) > cfg["input_chars"]
    ):
        history.pop(0)
        prompt = messages("answer", context)
    async for token in model.generate(http, "answer", prompt, trace):
        yield token


def event(name, data):
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {name}\ndata: {payload}\n\n"


async def stream(conn, message, user, version, start):
    spans = []
    trace = dict(
        id=message.key,
        version=version,
        build=build,
        state="cancelled",
        first=None,
        spans=spans,
        question=message.text,
    )
    answer = []
    draft = None
    try:
        yield event("start", message.key)
        async with asyncio.timeout(cfg["deadline"]), slots, client() as http:
            parts = execute(conn, http, user, message, version, spans)
            async for part in parts:
                if isinstance(part, Draft):
                    draft = part
                    continue
                if trace["first"] is None and part.strip():
                    trace["first"] = elapsed(start)
                answer.append(part)
                yield event("text", part)
        trace["state"] = "done"
    except (TimeoutError, LimitExceeded) as error:
        trace.update(state="limit", error=type(error).__name__)
    except Exception as error:
        trace.update(state="error", error=type(error).__name__)
    finally:
        trace["seconds"] = elapsed(start)
        trace["usd"] = sum(span.get("usd") or 0 for span in spans)
        store.finish_request(
            conn, user["owner"], message, "".join(answer), trace, draft
        )
    yield event("end", trace)


@app.post("/chat")
async def chat(
    msg: Message,
    user: User,
    conn: Database,
    version: Literal["baseline", "candidate"] = "baseline",
):
    start = time.monotonic()
    previous = store.begin_request(conn, user["owner"], msg)
    if previous:
        events = iter(
            [event("text", previous["answer"]), event("end", previous["trace"])]
        )
    else:
        events = stream(conn, msg, user, version, start)
    return StreamingResponse(events, media_type="text/event-stream")


@app.get("/health")
async def health():
    with db() as conn:
        count = one(conn, "SELECT count(*) AS n FROM chunks")["n"]
    async with client() as http:
        response = await http.get(domain + "/health")
        response.raise_for_status()
        try:
            response = await http.get(
                api + "/models/" + cfg["model"], headers=auth
            )
            llm = response.status_code
        except httpx.HTTPError:
            llm = 0
    return dict(chunks=count, llm=llm, build=build)


@app.get("/traces")
def traces(user: User):
    with db() as conn:
        return conn.execute(
            """
            SELECT started, session, key, state, answer, trace
            FROM requests WHERE owner = %s ORDER BY started DESC LIMIT 50
        """,
            (user["owner"],),
        ).fetchall()


@app.get("/")
def viewer():
    return FileResponse(Path(__file__).with_name("traces.html"))
