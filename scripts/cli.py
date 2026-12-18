import sys

import httpx

from nimbusdesk.client import base_url, chat
from nimbusdesk.core import tokens


def main(user, session, command, *args):
    if command == "token":
        print(tokens[user])
        return

    headers = {"Authorization": "Bearer " + tokens[user]}
    with httpx.Client(base_url=base_url, headers=headers, timeout=60) as http:
        if command == "chat":
            version, text = args
            for kind, data in chat(http, version, session, text):
                if kind == "text":
                    print(data, end="", flush=True)
                elif kind == "end":
                    print(
                        "\n",
                        {
                            k: v
                            for k, v in data.items()
                            if k not in ("spans", "question")
                        },
                    )
            return
        if command == "memory":
            value = args[1] if len(args) > 1 else None
            response = http.put("/memory/" + args[0], json={"value": value})
        elif command == "confirm":
            proposal, key = args
            response = http.post("/confirm/" + proposal, json={"key": key})
        else:
            raise SystemExit("use chat, memory, confirm or token")
        print(response.raise_for_status().json())


if __name__ == "__main__":
    main(*sys.argv[1:])
