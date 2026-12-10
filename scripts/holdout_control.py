"""Checkpoint the sequential holdout at completed thread boundaries."""

import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

RESERVE = 30
MAX_THREAD_ATTEMPTS = 8
RESTRICTIONS = {401, 402, 403, 404, 429}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic(path, data):
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.", encoding="utf-8", mode="w", delete=False
    ) as file:
        pending = Path(file.name)
        try:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def credential_digest(key, salt):
    return hmac.new(bytes.fromhex(salt), key.encode(), "sha256").hexdigest()


def provider_events(path, start=0):
    counts = Counter()
    if not path.exists():
        return counts
    with path.open("rb") as log:
        log.seek(start)
        for line in log:
            event = json.loads(line)
            field = str(event["status"]) if event["event"] == "response" else "requests"
            counts[field] += 1
    return counts


class HoldoutControl:
    def __init__(self, path, threads, seal, remaining, key, resume):
        self.path = path
        self.threads = threads
        self.raw = path / "raw"
        self.trace = path / "provider_http.jsonl"
        self.budget = remaining - RESERVE
        self.checkpoint = path / "checkpoint.json"
        self.in_flight = path / "in_flight.json"
        self.control = secrets.token_urlsafe(24)
        self.order = seal["thread_order"]
        salt = secrets.token_hex(16)
        self.state = {"seal": seal["seal_sha256"], "salt": salt, "credential": credential_digest(key, salt),
                      "completed": {}, "tools": None}
        if resume and not self.checkpoint.exists():
            if self.in_flight.exists() or self.trace.exists() or any(self.raw.glob("*.json")):
                raise RuntimeError("Prior inference evidence exists without a completed checkpoint")
        elif resume:
            self.state = read(self.checkpoint)
            count = len(self.state["completed"])
            if self.in_flight.exists():
                raise RuntimeError(
                    f"{count}/{len(self.order)} checkpointed. A thread was in flight at interruption. "
                    "Preserve its raw output and state for reconciliation before resuming."
                )
            if (
                self.state["seal"] != seal["seal_sha256"]
                or not hmac.compare_digest(self.state["credential"], credential_digest(key, self.state["salt"]))
                or list(self.state["completed"]) != self.order[:count]
                or self.state["completed"] != {p.stem: digest(p) for p in self.raw.glob("*.json")}
            ):
                raise RuntimeError("The sealed inputs, evaluation credential or completed outputs changed")

    def capture(self, session, tools_url):
        result = session.get(tools_url + "/__holdout_checkpoint", timeout=15,
                             headers={"X-Holdout-Control": self.control})
        result.raise_for_status()
        return result.json()

    def initialize(self, session, tools_url):
        snapshot = self.capture(session, tools_url)
        if self.state["tools"] is None:
            self.state["tools"] = snapshot
            atomic(self.checkpoint, self.state)
        elif snapshot != self.state["tools"]:
            raise RuntimeError("Tool state did not restore exactly from the last accepted checkpoint")

    def execute(self, session, agent_url, tools_url, evaluator, env):
        self.raw.mkdir(exist_ok=True)
        used = 0
        for tid in self.order[len(self.state["completed"]):]:
            if self.budget - used < MAX_THREAD_ATTEMPTS:
                self.pause("Request allowance cannot cover another complete thread", used)
                return False
            atomic(self.in_flight, {"thread": tid, "started": datetime.now(timezone.utc).isoformat()})
            offset = self.trace.stat().st_size if self.trace.exists() else 0
            with tempfile.TemporaryDirectory(prefix="trackaroo-one-thread-") as directory:
                shutil.copyfile(self.threads / f"{tid}.json", Path(directory) / f"{tid}.json")
                subprocess.run(
                    [sys.executable, "-c",
                     "import sys; from run_dev import run_threads; run_threads(*sys.argv[1:], reset=False, verbose=False)",
                     agent_url + "/process", tools_url, directory, str(self.raw)],
                    cwd=evaluator, env=env, check=True,
                )
            raw_path = self.raw / f"{tid}.json"
            result = read(raw_path)
            events = provider_events(self.trace, offset)
            used += events["requests"]
            snapshot = self.capture(session, tools_url)
            if result["http_status"] is None:
                atomic(self.path / "unsettled_tools.json", snapshot)
                self.pause(f"The client outcome for {tid} is uncertain. Reconcile the in-flight case before resuming.", used)
                return False
            self.state["completed"][tid] = digest(raw_path)
            self.state["tools"] = snapshot
            atomic(self.checkpoint, self.state)
            self.in_flight.unlink()
            print(f"{len(self.state['completed'])}/{len(self.order)} {tid} HTTP {result['http_status']}", flush=True)
            restrictions = [str(code) for code in sorted(RESTRICTIONS) if events[str(code)]]
            if restrictions and len(self.state["completed"]) < len(self.order):
                self.pause("Gemini returned HTTP " + ", ".join(restrictions), used)
                return False
        return True

    def pause(self, reason, used):
        completed = len(self.state["completed"])
        data = {
            "reason": reason, "completed": completed, "remaining": self.order[completed:],
            "attempts_this_session": used, "remaining_allowance": self.budget - used,
        }
        if self.in_flight.exists():
            data["in_flight"] = read(self.in_flight)["thread"]
        atomic(self.path / "pause.json", data)
        pending = ", ".join(data["remaining"])
        print(f"Holdout paused. {completed} completed, {len(data['remaining'])} remaining ({pending}). {reason}.",
              flush=True)

    def telemetry(self):
        counts = provider_events(self.trace)
        attempts = counts.pop("requests", 0)
        return {"requests": attempts, "responses_by_status": dict(counts),
                "attempts_without_http_response": attempts - sum(counts.values())}
