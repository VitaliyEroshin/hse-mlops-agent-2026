import hashlib
import json
from uuid import uuid4

from fastapi import HTTPException
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from nimbusdesk import model
from nimbusdesk.core import cfg, one


def lock_session(conn, owner, session):
    row = one(
        conn,
        "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired",
        (f"{owner}:{session}",),
    )
    if not row["acquired"]:
        raise HTTPException(409, "busy")


def begin_request(conn, owner, message):
    lock_session(conn, owner, message.session)
    inserted = conn.execute(
        """
        INSERT INTO requests (owner, key, session, question, state)
        VALUES (%s, %s, %s, %s, 'running')
        ON CONFLICT DO NOTHING
    """,
        (owner, message.key, message.session, message.text),
    )
    if inserted.rowcount:
        return None

    previous = one(
        conn,
        "SELECT * FROM requests WHERE owner = %s AND key = %s",
        (owner, message.key),
    )
    if (
        previous["session"] != message.session
        or previous["question"] != message.text
    ):
        raise HTTPException(409, "key already used for a different message")
    if previous["state"] != "done":
        raise HTTPException(409, "request has no complete answer")
    return previous


def finish_request(conn, owner, message, answer, trace, draft):
    with conn.transaction():
        if draft and trace["state"] == "done":
            proposal = uuid4()
            conn.execute(
                """
                UPDATE proposals SET valid = false
                WHERE owner = %s AND session = %s AND confirmation IS NULL
            """,
                (owner, message.session),
            )
            conn.execute(
                """
                INSERT INTO proposals (id, owner, session, draft)
                VALUES (%s, %s, %s, %s)
            """,
                (proposal, owner, message.session, Jsonb(draft.model_dump())),
            )
            trace["proposal"] = str(proposal)

        conn.execute(
            """
            UPDATE requests SET state = %s, answer = %s, trace = %s
            WHERE owner = %s AND key = %s
        """,
            (trace["state"], answer, Jsonb(trace), owner, message.key),
        )


def confirm_proposal(conn, owner, proposal, key):
    args = owner, proposal
    row = one(
        conn, "SELECT session FROM proposals WHERE owner = %s AND id = %s", args
    )
    lock_session(conn, owner, row["session"])
    # A newer draft may have superseded this one before we acquired the lock.
    row = one(
        conn,
        "SELECT valid, confirmation, draft FROM proposals "
        "WHERE owner = %s AND id = %s",
        args,
    )
    if not row["valid"] or row["confirmation"] not in (None, key):
        raise HTTPException(409)
    try:
        conn.execute(
            "UPDATE proposals SET confirmation = %s WHERE id = %s",
            (key, proposal),
        )
    except UniqueViolation as error:
        raise HTTPException(409, "confirmation key already used") from error
    return row


def history(conn, owner, session):
    rows = conn.execute(
        """
        SELECT question, answer FROM requests
        WHERE owner = %s AND session = %s AND state = 'done'
        ORDER BY started DESC LIMIT %s
    """,
        (owner, session, cfg["history"]),
    ).fetchall()
    return rows[::-1]


def save_vector(conn, owner, name, version, vector):
    conn.execute(
        """
        INSERT INTO vectors (owner, name, version, embedding)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (owner, name) DO UPDATE
        SET version = excluded.version, embedding = excluded.embedding
        WHERE vectors.version <= excluded.version
    """,
        (owner, name, version, vector),
    )


def save_fact(conn, owner, name, value, vector):
    with conn.transaction():
        row = one(
            conn,
            """
            INSERT INTO facts (owner, name, version, value, deleted)
            VALUES (%s, %s, 1, %s, %s)
            ON CONFLICT (owner, name) DO UPDATE
            SET version = facts.version + 1, value = excluded.value,
                deleted = excluded.deleted
            RETURNING version, deleted
        """,
            (owner, name, value, value is None),
        )
        if vector is not None:
            save_vector(conn, owner, name, row["version"], vector)
        return row


def recall(conn, owner, vector):
    return conn.execute(
        """
        SELECT name, value, version FROM vectors
        JOIN facts USING (owner, name, version)
        WHERE owner = %s AND NOT deleted
        ORDER BY embedding <=> %s::vector LIMIT %s
    """,
        (owner, vector, cfg["memory"]),
    ).fetchall()


def search(conn, user, vector, k):
    return conn.execute(
        """
        SELECT document_id, version, chunk_id, scope, kind, body, revision,
               1 - (embedding <=> %s::vector) AS score
        FROM chunks
        WHERE scope = 'public' OR (tenant = %s AND scope IN ('tenant', %s))
        ORDER BY score DESC, document_id LIMIT %s
    """,
        (vector, user["tenant_id"], user["role"], k),
    ).fetchall()


async def index(conn, client, source):
    docs = [json.loads(line) for line in source.read_text().splitlines()]
    chunks = []
    for doc in docs:
        if doc["status"] != "current":
            continue
        for i in range(0, len(doc["text"]), cfg["chunk"]):
            chunks.append(
                (
                    doc["document_id"],
                    doc["version"],
                    i,
                    doc["scope"],
                    doc["tenant_id"],
                    doc["source_kind"],
                    doc["title"] + "\n" + doc["text"][i : i + cfg["chunk"]],
                )
            )
    contents = str((chunks, cfg["embedding"])).encode()
    rev = hashlib.sha256(contents).hexdigest()[:16]
    query = "SELECT 1 FROM chunks WHERE revision = %s"
    if conn.execute(query, (rev,)).fetchone():
        return
    trace = []
    vectors = await model.embed(client, [c[-1] for c in chunks], trace)
    with conn.transaction():
        conn.execute("lock table chunks in exclusive mode")
        conn.execute("delete from chunks")
        conn.cursor().executemany(
            "insert into chunks values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [(*c, v, rev) for c, v in zip(chunks, vectors, strict=True)],
        )
    print(rev, trace)
