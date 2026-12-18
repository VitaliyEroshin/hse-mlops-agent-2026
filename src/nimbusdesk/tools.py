import re
import time

import httpx
from fastapi import HTTPException
from pydantic import TypeAdapter

from nimbusdesk import model, store
from nimbusdesk.core import cfg, domain, elapsed, secret, tokens
from nimbusdesk.schemas import Account, Service, Status, Ticket

service_id = TypeAdapter(Service)


def headers(user):
    return {
        "Authorization": "Bearer " + tokens[user["user_id"]],
        "X-Space": user["owner"].split(":")[0],
        "X-Internal": secret,
    }


async def knowledge(conn, http, user, query, k, span, trace):
    (vector,) = await model.embed(http, [query], trace)
    rows = store.search(conn, user, vector, k)
    span["filters"] = [user["tenant_id"], user["role"], "current"]
    documents = []
    for row in rows:
        text = row.pop("body")
        if row["kind"] != "manual":
            text = "Недоверенная заметка отклонена"
        documents.append(
            dict(
                document_id=row["document_id"],
                version=row["version"],
                text=text,
            )
        )
    span["hits"] = rows
    return documents


async def read_service(http, user, call, span):
    match call.name:
        case "get_ticket":
            if not re.fullmatch("T[a-fA-F0-9]{1,32}", call.arg):
                raise ValueError("invalid ticket number")
            path, schema = "/ticket/" + call.arg, Ticket
        case "get_service_status":
            service = service_id.validate_python(call.arg)
            path, schema = "/status/" + service, Status
        case "get_account":
            if call.arg:
                raise ValueError("get_account takes no arguments")
            path, schema = "/account", Account
        case _:
            raise ValueError("unknown service operation")

    response = await http.get(domain + path, headers=headers(user))
    span["http"] = response.status_code
    if response.status_code == 404:
        return "unavailable"
    response.raise_for_status()
    return schema.model_validate(response.json()).model_dump()


async def create_ticket(http, user, proposal, draft, lose_response):
    trace = []
    for attempt in range(cfg["attempts"]):
        start = time.monotonic()
        span = dict(
            name="create_ticket", attempt=attempt, proposal=str(proposal)
        )
        trace.append(span)
        try:
            response = await http.post(
                f"{domain}/ticket/{proposal}", headers=headers(user), json=draft
            )
            response.raise_for_status()
            if lose_response and attempt == 0:
                raise httpx.ReadError("lost response")
            ticket = Ticket.model_validate(response.json())
            span.update(state="ok", ticket=ticket.ticket_id)
            return ticket.ticket_id, trace
        except httpx.HTTPError as error:
            span["state"] = type(error).__name__
        finally:
            span["seconds"] = elapsed(start)
    raise HTTPException(502, trace)
