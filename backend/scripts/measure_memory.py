"""Start the real server, use both models, and print start time and peak memory. Linux only.

Run from backend/ with DATABASE_URL set to a throwaway database:
python scripts/measure_memory.py
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

PORT = 8123
PASSWORD = "only-for-this-measurement"
URL = f"http://127.0.0.1:{PORT}"


def call(path: str, body: dict | None = None, token: str = ""):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        URL + path, data, {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def memory(pid: int, name: str) -> int:
    """VmHWM: the most real memory the process ever used. VmRSS: what it uses now. In MB."""
    lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    return int(next(line for line in lines if line.startswith(name)).split()[1]) // 1024


def main() -> None:
    begin = time.monotonic()
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)]
    server = subprocess.Popen(
        command,
        env={
            **os.environ,
            "LOAD_MODELS": "intent,risk,attack,search",
            "REVIEWER_PASSWORD": PASSWORD,
            "SESSION_SECRET": "only-for-this-measurement",
        },
    )
    try:
        while True:
            try:
                health = call("/health")
                break
            except OSError:
                if server.poll() is not None or time.monotonic() - begin > 120:
                    raise SystemExit("The server did not start") from None
                time.sleep(0.05)
        print(f"start time: {time.monotonic() - begin:.1f} s")
        print(f"health: {health}")
        if set(health["models"].values()) != {"ok"} or health["db"] != "ok":
            raise SystemExit("A model or the database is not working")
        print(f"after start: {memory(server.pid, 'VmRSS')} MB")

        customers = call("/customers")
        for customer in customers:  # each one uses the intent model and the risk model
            session = call("/sessions", {"customer_id": customer["id"]})["session_id"]
            ids = {"session_id": session, "client_id": str(uuid.uuid4())}
            call("/chat", {**ids, "text": "Can you raise my credit limit to 5,00,000?"})
        print(f"after {len(customers)} chats: {memory(server.pid, 'VmRSS')} MB")
        token = call("/review/login", {"password": PASSWORD})["token"]
        for question in ("how old may a fee be", "a long question about new cards " * 9):
            begin = time.monotonic()
            found = call("/review/rules", {"question": question}, token)
            if not found["passages"]:
                raise SystemExit("The search found nothing")
        print(f"after searches: {memory(server.pid, 'VmRSS')} MB")
        print(f"one search: {1000 * (time.monotonic() - begin):.0f} ms")
        print(f"peak: {memory(server.pid, 'VmHWM')} MB")
    finally:
        server.terminate()
        server.wait(timeout=20)


if __name__ == "__main__":
    main()
