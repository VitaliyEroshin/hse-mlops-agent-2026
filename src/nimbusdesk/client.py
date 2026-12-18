import json
import os
from uuid import uuid4

base_url = os.getenv("AGENT", "http://127.0.0.1:8130")


def chat(http, version, session, text):
    body = {"session": session, "key": uuid4().hex, "text": text}
    with http.stream(
        "POST", "/chat", params={"version": version}, json=body
    ) as response:
        response.raise_for_status()
        kind = ""
        for line in response.iter_lines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                yield kind, json.loads(line[6:])
                if kind == "end":
                    return
    raise RuntimeError("missing end event")
