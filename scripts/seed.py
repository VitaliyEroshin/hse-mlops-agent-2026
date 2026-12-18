import asyncio
from pathlib import Path

import httpx

from nimbusdesk.core import cfg, db
from nimbusdesk.model import embed
from nimbusdesk.store import index, save_vector


async def seed():
    with db() as conn:
        conn.execute(Path("schema.sql").read_text())
        async with httpx.AsyncClient(timeout=cfg["timeout"]) as client:
            await index(conn, client, Path("data/knowledge.jsonl"))
            for row in conn.execute(
                "select * from facts where not deleted"
            ).fetchall():
                (vector,) = await embed(client, [row["value"]], [])
                save_vector(
                    conn, row["owner"], row["name"], row["version"], vector
                )


if __name__ == "__main__":
    asyncio.run(seed())
