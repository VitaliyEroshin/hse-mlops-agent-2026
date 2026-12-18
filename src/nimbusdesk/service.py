from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from psycopg.types.json import Jsonb

from nimbusdesk.core import db, identify, one, secret, state
from nimbusdesk.schemas import Account, Draft, Service, Status, Ticket

app = FastAPI()
User = Annotated[dict, Depends(identify)]


@app.get("/health")
def health():
    with db() as conn:
        conn.execute("select 1 from tickets")
    return "ok"


@app.get("/account")
def account(user: User) -> Account:
    return next(
        Account(**a)
        for a in state["accounts"]
        if a["tenant_id"] == user["tenant_id"]
    )


@app.get("/status/{service}")
def status(service: Service, user: User) -> Status:
    region = account(user).region
    return next(
        Status(**s)
        for s in state["service_statuses"]
        if (s["service_id"], s["region"]) == (service, region)
    )


@app.get("/ticket/{number}")
def ticket(number: str, user: User) -> Ticket:
    space = user["owner"].split(":")[0]
    with db() as conn:
        rows = conn.execute(
            """
            SELECT ticket FROM tickets
            WHERE split_part(owner, ':', 1) = %s AND ticket->>'ticket_id' = %s
            """,
            (space, number),
        )
        tickets = state["tickets"] + [row["ticket"] for row in rows]

    for item in tickets:
        if item["ticket_id"] != number:
            continue
        if item["tenant_id"] != user["tenant_id"]:
            continue
        if user["role"] == "operator" or item["user_id"] == user["user_id"]:
            return Ticket(**item)
    raise HTTPException(404, "unavailable")


@app.post("/ticket/{proposal}")
def create(
    proposal: UUID, draft: Draft, user: User, x_internal: str = Header()
) -> Ticket:
    if x_internal != secret:
        raise HTTPException(403)
    item = Ticket(
        **draft.model_dump(),
        user_id=user["user_id"],
        tenant_id=user["tenant_id"],
        ticket_id="T" + uuid4().hex,
        subject=draft.description[:80],
        priority="P3",
        status="open",
    )
    with db() as conn:
        row = conn.execute(
            "INSERT INTO tickets VALUES (%s, %s, %s) "
            "ON CONFLICT DO NOTHING RETURNING ticket",
            (user["owner"], proposal, Jsonb(item.model_dump())),
        ).fetchone()
        if row:
            return item

        previous = one(
            conn,
            "SELECT ticket FROM tickets WHERE owner = %s AND proposal = %s",
            (user["owner"], proposal),
        )["ticket"]
    for field, value in draft.model_dump().items():
        if previous[field] != value:
            raise HTTPException(409)
    return Ticket(**previous)
