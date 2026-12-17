"""Drive one real run over a paired phone socket and print its first-word timing breakdown (item 3257).

Usage::

    uv run python scripts/first_word_timing.py --goal "Say hello in one short sentence." --mode chat

On the Mac, run it against the real daemon and provider. Pass ``--thread-id`` to reuse a chat (the stream opens before
the message is sent); pass ``--log`` when the daemon's log is not at ``DOT_LOG_DIR/dotx.log``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any

import httpx

TARGET_MS: float = 2000.0
MARKS: tuple[str, ...] = (
    "request_received",
    "run_started",
    "prompt_built",
    "provider_first_token",
    "first_delta_sent",
)


def _stream(url: str, token: str, events: queue.Queue[tuple[str, Any]], timeout: float) -> None:
    headers: dict[str, str] = {
        "Authorization": f"Bearer {token}",
        "Accept": "text/event-stream",
        "X-Dot-Heartbeat": "30",
    }
    try:
        with httpx.stream("GET", url, headers=headers, timeout=timeout) as response:
            kind, data = "", ""
            for line in response.iter_lines():
                if line.startswith("event: "):
                    kind = line[7:]
                elif line.startswith("data: "):
                    data = line[6:]
                elif line == "" and kind:
                    with contextlib.suppress(json.JSONDecodeError):
                        events.put((kind, json.loads(data)))
                    kind, data = "", ""
    except Exception as error:  # noqa: BLE001 - the main thread reports it
        events.put(("error", error))


def _first_delta(events: queue.Queue[tuple[str, Any]], timeout: float, run_id: str) -> float | None:
    deadline: float = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            kind, data = events.get(timeout=max(0.05, deadline - time.monotonic()))
        except queue.Empty:
            return None
        if kind == "error":
            raise SystemExit(f"the phone stream failed: {data}")
        if kind == "delta" and isinstance(data, dict) and data.get("run_id") == run_id:
            event: Any = data.get("data")
            if (
                isinstance(event, dict)
                and event.get("kind") in ("text", "thinking")
                and str(event.get("text") or "").strip()
            ):
                return time.monotonic()
    return None


def _marks(path: Path, offset: int, run_id: str, timeout: float) -> list[dict[str, Any]]:
    deadline: float = time.monotonic() + timeout
    while True:
        entries: list[dict[str, Any]] = []
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(offset)
                for line in handle:
                    with contextlib.suppress(json.JSONDecodeError):
                        entry: Any = json.loads(line)
                        if isinstance(entry, dict) and entry.get("event") == "first_word_timing":
                            entries.append(entry)
        except OSError:
            pass
        request_id: Any = next(
            (
                entry.get("request_id")
                for entry in entries
                if entry.get("run_id") == run_id and entry.get("mark") == "run_started"
            ),
            None,
        )
        selected: list[dict[str, Any]] = [
            entry
            for entry in entries
            if entry.get("run_id") == run_id or (request_id is not None and entry.get("request_id") == request_id)
        ]
        if any(entry.get("mark") == "first_delta_sent" for entry in selected) or time.monotonic() >= deadline:
            return selected
        time.sleep(0.1)


def _print(marks: list[dict[str, Any]], socket_ms: float, run_id: str, thread_id: str, mode: str) -> None:
    by_mark: dict[str, dict[str, Any]] = {str(entry.get("mark")): entry for entry in marks}
    request_id: Any = next((entry.get("request_id") for entry in marks if entry.get("run_id") == run_id), None)
    print(f"run_id: {run_id}\nthread_id: {thread_id}\nmode: {mode}\nrequest_id: {request_id}\n")
    print(f"{'mark':<24} {'ms from request':>16} {'delta ms':>10}")
    previous: float | None = None
    for mark in MARKS:
        entry: dict[str, Any] | None = by_mark.get(mark)
        if entry is None:
            print(f"{mark:<24} {'missing':>16} {'-':>10}")
            continue
        ms: float = float(entry.get("ms", 0.0))
        delta: str = "-" if previous is None else f"{ms - previous:.1f}"
        print(f"{mark:<24} {ms:>16.1f} {delta:>10}")
        previous = ms
    print(f"{'socket first delta':<24} {socket_ms:>16.1f} {'-':>10}")
    total: Any = by_mark.get("first_delta_sent", {}).get("ms")
    if total is not None:
        verdict: str = "PASS" if float(total) <= TARGET_MS else "FAIL"
        print(f"\ntarget {TARGET_MS:.0f} ms: {verdict} (server {float(total):.1f} ms, socket {socket_ms:.1f} ms)")
    else:
        print(f"\ntarget {TARGET_MS:.0f} ms: no first_delta_sent mark (socket {socket_ms:.1f} ms)")


def main() -> int:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--token", help="main token; default: DOT_HOME/api-token")
    parser.add_argument("--log", type=Path, help="daemon log file; default: DOT_LOG_DIR/dotx.log")
    parser.add_argument("--goal", default="Reply with one short sentence: the first-word timing check is running.")
    parser.add_argument("--mode", choices=("chat", "task", "research"), default="chat")
    parser.add_argument("--model")
    parser.add_argument("--agent-id")
    parser.add_argument("--thread-id")
    parser.add_argument("--timeout", type=float, default=60.0)
    args: argparse.Namespace = parser.parse_args()

    base: str = args.base_url.rstrip("/")
    home: Path = Path(os.environ.get("DOT_HOME") or Path.home() / "Library/Application Support/Dot")
    token: str = args.token or (home / "api-token").read_text(encoding="utf-8").strip()
    log_path: Path = args.log or Path(os.environ.get("DOT_LOG_DIR") or Path.home() / "Library/Logs/Dot") / "dotx.log"
    offset: int = log_path.stat().st_size if log_path.exists() else 0
    events: queue.Queue[tuple[str, Any]] = queue.Queue()
    thread_id: str | None = args.thread_id
    with httpx.Client(base_url=base, timeout=30.0) as http:
        code: str = str(http.post("/api/phone/pairing", headers={"Authorization": f"Bearer {token}"}).json()["code"])
        phone: str = str(http.post("/api/phone/pair", json={"code": code}).json()["token"])
        phone_id: str | None = phone.split(".")[1] if phone.startswith("phone.") else None
        headers: dict[str, str] = {"Authorization": f"Bearer {phone}"}
        if thread_id is not None:
            threading.Thread(
                target=_stream,
                args=(f"{base}/api/threads/{thread_id}/stream", phone, events, args.timeout),
                daemon=True,
            ).start()
            time.sleep(0.5)
        body: dict[str, Any] = {"goal": args.goal, "mode": args.mode, "source": "ui"}
        if thread_id is not None:
            body["thread_id"] = thread_id
        if args.model:
            body["model"] = args.model
        if args.agent_id:
            body["agent_id"] = args.agent_id
        started: float = time.monotonic()
        run: dict[str, Any] = http.post("/api/runs", headers=headers, json=body).json()
        run_id: str = str(run["id"])
        thread_id = str(run["thread_id"])
        if args.thread_id is None:
            threading.Thread(
                target=_stream,
                args=(f"{base}/api/threads/{thread_id}/stream", phone, events, args.timeout),
                daemon=True,
            ).start()
        socket_at: float | None = _first_delta(events, args.timeout, run_id)
        if socket_at is None:
            raise SystemExit("no streamed delta arrived before the timeout")
        socket_ms: float = (socket_at - started) * 1000.0
        _print(_marks(log_path, offset, run_id, 5.0), socket_ms, run_id, thread_id, args.mode)
        if phone_id:
            with contextlib.suppress(httpx.HTTPError):
                http.delete(f"/api/phone/phones/{phone_id}", headers={"Authorization": f"Bearer {token}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
