import hashlib
import hmac
import json
import os
import time
import tomllib
from pathlib import Path

import psycopg
from fastapi import Header, HTTPException
from psycopg.rows import dict_row

cfg = tomllib.loads(Path("settings.toml").read_text())
state = json.loads(Path("data/service_state.json").read_text())
tokens = json.loads(os.environ["TOKENS"])
secret = os.environ["INTERNAL"]
api = "https://api.openai.com/v1"
auth = {"Authorization": "Bearer " + os.getenv("OPENAI_API_KEY", "")}
domain = os.getenv("DOMAIN", "http://127.0.0.1:8131")


class LimitExceeded(ValueError):
    pass


def db():
    return psycopg.Connection[dict].connect(
        os.environ["DATABASE_URL"],
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=3,
    )


def one(conn, sql, args=()):
    row = conn.execute(sql, args).fetchone()
    if row is None:
        raise HTTPException(404, "unavailable")
    return row


def identify(
    authorization: str = Header(),
    x_space: str = Header("live", pattern=r"^[a-z0-9-]{1,80}$"),
    x_internal: str = Header(""),
):
    if x_space != "live" and not hmac.compare_digest(x_internal, secret):
        raise HTTPException(403)
    for user in state["identities"]:
        uid = user["user_id"]
        if hmac.compare_digest(authorization, "Bearer " + tokens[uid]):
            return dict(user, owner=x_space + ":" + uid)
    raise HTTPException(401)


def elapsed(start):
    return round(time.monotonic() - start, 4)


def revision():
    digest = hashlib.sha256()
    for path in sorted(
        [
            *Path("src/nimbusdesk").glob("*.py"),
            Path("scripts/bench.py"),
            Path("settings.toml"),
            Path("schema.sql"),
            Path("uv.lock"),
            *Path("data").glob("*json*"),
        ]
    ):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]
