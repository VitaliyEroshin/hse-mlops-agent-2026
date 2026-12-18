import json
import secrets
from pathlib import Path

users = json.loads(Path("data/service_state.json").read_text())["identities"]
tokens = {u["user_id"]: secrets.token_hex(24) for u in users}
with Path(".env").open("x") as f:
    f.write(
        f"TOKENS='{json.dumps(tokens)}'\nINTERNAL={secrets.token_hex(32)}\n"
    )
