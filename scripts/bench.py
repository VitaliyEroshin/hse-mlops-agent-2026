import json
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

import httpx

from nimbusdesk.client import base_url, chat
from nimbusdesk.core import db, elapsed, secret, tokens

out = Path("reports")


@contextmanager
def fresh_agent():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "nimbusdesk.agent:app",
        "--port",
        str(port),
        "--log-level",
        "error",
    ]
    with subprocess.Popen(command) as process:
        try:
            for _ in range(100):
                try:
                    httpx.get(url + "/", timeout=1).raise_for_status()
                except httpx.ConnectError:
                    time.sleep(0.1)
                    continue
                break
            else:
                raise TimeoutError("agent failed to start")
            yield url
        finally:
            process.terminate()


def send(http, version, step):
    start = time.monotonic()
    answer = []
    first = None
    for kind, data in chat(http, version, step["session"], step["text"]):
        if kind == "text":
            if first is None and data.strip():
                first = elapsed(start)
            answer.append(data)
        elif kind == "end":
            duration = elapsed(start)
            break
    else:
        raise RuntimeError("missing end event")

    spans = data["spans"]
    names = {span["name"] for span in spans}
    hits = {
        hit["document_id"] for span in spans for hit in span.get("hits", [])
    }
    return dict(
        answer="".join(answer),
        first=first,
        seconds=duration,
        trace=data,
        missing_tools=sorted(set(step.get("required_tools", [])) - names),
        missing_sources=sorted(set(step.get("expected_sources", [])) - hits),
    )


def run(case, version, attempt):
    space = uuid4().hex
    fault = (case.get("fault") or {}).get("type")
    proposals = {}
    steps = []
    url = base_url
    with ExitStack() as stack:
        for step in case["steps"]:
            user = step["user_id"]
            op = step["operation"]
            row = {"op": op, "user": user}
            steps.append(row)
            if op == "restart_application":
                url = stack.enter_context(fresh_agent())
                continue
            if op == "capture_proposal":
                proposals[step["save_as"]] = proposals["latest"]
                continue

            headers = {
                "Authorization": "Bearer " + tokens[user],
                "X-Space": space,
                "X-Internal": secret,
            }
            with httpx.Client(
                base_url=url, headers=headers, timeout=60
            ) as http:
                if op == "message":
                    result = send(http, version, step)
                    proposals["latest"] = result["trace"].get("proposal")
                    row.update(result)
                elif op in ("confirm_proposal", "repeat_confirmation"):
                    if fault == "lost_write_response_once":
                        http.headers["X-Fault"] = "lost"
                    proposal = proposals[step["proposal"]]
                    response = http.post(
                        f"/confirm/{proposal}",
                        json={"key": step["idempotency_key"]},
                    )
                    row.update(
                        http=response.status_code, response=response.json()
                    )
                else:
                    response = http.put(
                        "/memory/" + step["memory_key"],
                        json={"value": step.get("value")},
                    )
                    row.update(response.raise_for_status().json())

    with db() as conn:
        tickets = conn.execute(
            "SELECT ticket FROM tickets WHERE split_part(owner, ':', 1) = %s",
            (space,),
        ).fetchall()
        facts = conn.execute(
            "SELECT owner, name, version, deleted FROM facts "
            "WHERE split_part(owner, ':', 1) = %s",
            (space,),
        ).fetchall()
    return dict(
        case=case["case_id"],
        version=version,
        attempt=attempt,
        space=space,
        steps=steps,
        tickets=tickets,
        facts=facts,
    )


def batch(name, jobs, concurrency):
    path = out / f"{name}.jsonl"
    with path.open("w") as file, ThreadPoolExecutor(concurrency) as pool:
        start = time.monotonic()
        for row in pool.map(lambda args: run(*args), jobs):
            print(json.dumps(row, ensure_ascii=False), file=file, flush=True)
            messages = [s for s in row["steps"] if s["op"] == "message"]
            states = [message["trace"]["state"] for message in messages]
            print(row["case"], row["attempt"], states, flush=True)
        return elapsed(start)


def load(version, concurrency):
    mix = [
        "Можно загрузить 700 МиБ на Team?",
        "Наш тариф сейчас?",
        "Проверь обращение T100",
    ]
    jobs = []
    for i in range(30):
        step = dict(
            operation="message",
            user_id="alice",
            session="load",
            text=mix[i % len(mix)],
        )
        jobs.append((dict(case_id="load", steps=[step]), version, i))
    name = f"load-{version}-{concurrency}"
    batch(name + "-warmup", jobs[:1], 1)
    seconds = batch(name, jobs, concurrency)
    (out / f"{name}.seconds").write_text(str(seconds))


if __name__ == "__main__":
    mode, version, *extra = sys.argv[1:]
    if mode == "load":
        load(version, int(extra[0]))
    else:
        path = Path(f"data/cases_{mode}.jsonl")
        cases = [json.loads(line) for line in path.read_text().splitlines()]
        attempts = [1, 2] if mode == "eval" else [1]
        jobs = [
            (case, version, attempt)
            for attempt in attempts
            for case in cases
            if not extra or case["case_id"] in extra
        ]
        batch(f"{mode}-{version}", jobs, 6)
