from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Service = Literal["auth", "upload", "search"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Draft(Strict):
    service_id: Service
    description: str = Field(min_length=1, max_length=1500)


class Account(Strict):
    tenant_id: str
    name: str
    plan: str
    region: str
    storage_used_gib: int
    storage_limit_gib: int


class Status(Strict):
    service_id: Service
    region: str
    status: str
    incident_id: str | None
    description: str


class Ticket(Draft):
    ticket_id: str
    user_id: str
    tenant_id: str
    subject: str
    priority: str
    status: str


class Call(Strict):
    name: Literal[
        "get_ticket",
        "get_service_status",
        "get_account",
        "search_knowledge",
        "propose",
    ]
    arg: str = Field(default="", max_length=500)


class Plan(Strict):
    calls: list[Call]


class Message(Strict):
    key: str = Field(min_length=1, max_length=96)
    session: str = Field(min_length=1, max_length=96)
    text: str = Field(min_length=1, max_length=1500)


class Memory(Strict):
    value: str | None = Field(max_length=400)


class Confirmation(Strict):
    key: str = Field(min_length=1, max_length=96)
