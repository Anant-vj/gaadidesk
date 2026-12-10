"""Run the official evaluator against an isolated copy of the frozen candidate."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, pstdev
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import requests

from benchmark_tune import _resolve_provider_api_key

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = "8d9239a0f25a6b0eefa4b295196298928f6e1a9c"
ARCHIVE_MANIFEST_SHA256 = "1072dc2ba83aa38b9a666179e7b3d6c20096ab334a83f403b10eda56407a5274"
MODEL = "gemini-3.5-flash-lite"
PROMPT_VERSION = "v4"
CHAOS = {"FAILURE_RATE": "0.15", "MIN_DELAY_MS": "1000", "MAX_DELAY_MS": "3000"}
ARCHIVE_PATHS = (
    "agent", "mock-tools", "schema", "eval/run_dev.py", "eval/score.py",
    "eval/requirements.txt", "docker-compose.yml", "dev/labelled",
)
RESULT_KEYS = ("intent_f1", "field_accuracy", "escalation_recall", "avg_llm_calls", "avg_tokens")


def write_json(path: Path, data: object) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)
        file.write("\n")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def export_candidate(directory: Path) -> dict[str, str]:
    archive = subprocess.check_output(
        # Run 1 inherited autocrlf=true. Pin it so repeated archives have identical file bytes.
        ["git", "-c", "core.autocrlf=true", "archive", "--format=zip", CANDIDATE, *ARCHIVE_PATHS],
        cwd=ROOT,
    )
    with zipfile.ZipFile(io.BytesIO(archive)) as snapshot:
        snapshot.extractall(directory)
        return {
            entry.filename: hashlib.sha256(snapshot.read(entry)).hexdigest()
            for entry in snapshot.infolist() if not entry.is_dir()
        }


def check_gemini_transport() -> None:
    """Make an unauthenticated reachability check without spending inference quota."""
    try:
        with urlopen("https://generativelanguage.googleapis.com/", timeout=8):
            pass
    except HTTPError as exc:
        if exc.code not in (401, 403, 404, 405):
            raise RuntimeError(f"Gemini transport preflight returned HTTP {exc.code}") from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Gemini transport preflight failed: {exc}") from None


def reserve_ports() -> tuple[int, int]:
    with socket.socket() as tools_socket, socket.socket() as agent_socket:
        tools_socket.bind(("127.0.0.1", 0))
        agent_socket.bind(("127.0.0.1", 0))
        return tools_socket.getsockname()[1], agent_socket.getsockname()[1]


def stop_service(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def wait_ready(session: requests.Session, process: subprocess.Popen, url: str) -> dict:
    for _ in range(80):
        if process.poll() is not None:
            break
        try:
            response = session.get(url, timeout=1)
            if response.ok:
                return response.json()
        except requests.RequestException:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Service failed to start at {url}; check the private run logs")


def summarize_reports() -> dict:
    directory = ROOT / "eval/reports"
    official = [
        read_json(path) for number in range(1, 4)
        if (path := directory / f"official_run_{number:02d}.json").is_file()
    ]
    metrics: dict[str, list] = {
        name: [row["official_score"][name] for row in official]
        for name in (*RESULT_KEYS, "booking_accuracy", "latency_p50_ms", "latency_p95_ms")
    }
    for key in ("threads_with_primary_fallback_or_zero_attempts", "primary_fallback_warnings"):
        metrics[key] = [row["supplemental"]["provider_observations"][key] for row in official]
    variance = {}
    for name, values in metrics.items():
        observed = [value for value in values if value is not None]
        if len(observed) > 1:
            variance[name] = {
                "values": values, "mean": mean(observed), "min": min(observed), "max": max(observed),
                "population_stddev": pstdev(observed),
            }
    report = {"completed_official_runs": [row["run_id"] for row in official], "official_variance": variance}
    holdout = directory / "holdout_run_01.json"
    if holdout.is_file():
        report.update(generalization_gap(read_json(holdout)["official_score"]))
    return report


def generalization_gap(evaluation: dict) -> dict:
    directory = ROOT / "eval/reports"
    baselines = {
        "exposed_tune": read_json(directory / "tune40_gemini_35_flash_lite_v4_verify.json"),
        "official_run_01": read_json(directory / "official_run_01.json")["official_score"],
    }
    fields = (*RESULT_KEYS, "booking_accuracy", "lead_precision", "lead_recall", "injection_detection_rate")
    return {
        f"holdout_minus_{name}": {
            key: evaluation[key] - baseline[key] for key in fields
            if evaluation[key] is not None and baseline[key] is not None
        } for name, baseline in baselines.items()
    }


def run(mode: str, number: int, remaining_gemini: int | None = None, resume: bool = False) -> None:
    is_official = mode == "official"
    is_holdout = mode == "holdout"
    live = mode != "offline"
    run_id = f"official_run_{number:02d}" if is_official else f"{mode}_run_01"
    artifact = ROOT / "eval" / "outputs" / run_id
    results_path = ROOT / "results.json"
    holdout_report = ROOT / "eval/reports/holdout_run_01.json"
    if is_official and number > 1 and not holdout_report.is_file():
        raise RuntimeError("Complete and score the independent holdout before repeating official evaluation")
    if is_official and number > 1:
        prior = ROOT / "eval/reports" / f"official_run_{number - 1:02d}.json"
        if not results_path.is_file() or not prior.is_file():
            raise RuntimeError("Complete and score the preceding official run before repeating it")
    if is_official and number == 1 and results_path.exists():
        raise RuntimeError("The designated results.json already exists")
    if artifact.exists() and not resume:
        raise RuntimeError(f"Run directory already exists: {artifact}")
    if resume and (not artifact.is_dir() or holdout_report.exists()):
        raise RuntimeError("Resume requires a paused holdout with a saved checkpoint and no final report")

    key = _resolve_provider_api_key("gemini") if live else ""
    if live and not key:
        raise RuntimeError("No configured Gemini evaluation credential")
    holdout = None
    if is_holdout:
        from annotate_holdout import validate_seal
        from holdout_control import HoldoutControl, RESERVE, atomic

        holdout = validate_seal()
        if not results_path.is_file() or not (ROOT / "eval/reports/official_run_01.json").is_file():
            raise RuntimeError("The designated Official Run 1 artifacts are missing")
        if remaining_gemini is None or not RESERVE <= remaining_gemini <= 500:
            raise RuntimeError("Supply the freshly verified remaining Gemini requests with --remaining-gemini")
    if live:
        check_gemini_transport()

    with ExitStack() as stack:
        candidate = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="trackaroo-frozen-")))
        hashes = export_candidate(candidate)
        hash_manifest = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if hashlib.sha256(hash_manifest).hexdigest() != ARCHIVE_MANIFEST_SHA256:
            raise RuntimeError("Frozen archive differs from the designated first run")
        threads, labels, count = candidate / "dev/labelled/threads", candidate / "dev/labelled/labels", 60
        if holdout:
            from annotate_holdout import THREADS, LABELS

            threads, labels, count = THREADS, LABELS, 40
        expected_ids = {f"D{i:03d}" for i in (range(61, 101) if is_holdout else range(1, 61))}
        if any({p.stem for p in path.glob("*.json")} != expected_ids for path in (threads, labels)):
            raise RuntimeError("Thread or label filenames differ from the approved partition")

        artifact.mkdir(parents=True, exist_ok=resume)
        controller = None
        if holdout:
            lock = artifact / "active.lock"
            with lock.open("x", encoding="utf-8") as handle:
                handle.write(str(os.getpid()))
            stack.callback(lock.unlink)
            controller = HoldoutControl(artifact, threads, holdout, remaining_gemini, key, resume)
        restore = bool(controller and controller.state["tools"] is not None)
        tools_port, agent_port = reserve_ports()
        tools_url = f"http://127.0.0.1:{tools_port}"
        agent_url = f"http://127.0.0.1:{agent_port}"
        settings = {
            "MOCK_TOOLS_URL": tools_url,
            "LLM_PROVIDER": "gemini",
            "LLM_MODEL": MODEL,
            "LLM_STRONG_MODEL": "",
            "ENABLE_SECONDARY_VERIFICATION": "true",
            "PROCESS_DEADLINE_S": "112.0",
            "SERIALIZATION_MARGIN_S": "1.5",
            "WORKSPACE_ENABLED": "false",
            "DATABASE_URL": "",
            "DEMO_MODE": "false",
            "LOG_LEVEL": "INFO",
        }
        env = os.environ.copy()
        excluded = {"SEED", "PYTHONPATH", "GEMINI_API_KEY", "GROQ_API_KEY",
                    "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "LLM_API_KEY"}
        env = {k: v for k, v in env.items() if k.upper() not in excluded}
        env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1", NO_PROXY="127.0.0.1,localhost")
        manifest = {
            "run_id": run_id,
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "candidate": CANDIDATE,
            "source_sha256": hashes,
            "prompt_version": PROMPT_VERSION,
            "role": "source for results.json" if is_official and number == 1 else mode,
            "configured_for_live_inference": live,
            "runtime_settings": settings,
            "effective_strong_model": MODEL,
            "cross_provider_fallback": False,
            "mock_tools": CHAOS | {"SEED": None},
            "python": sys.version,
            "runtime_dependencies": subprocess.check_output(
                [sys.executable, "-m", "pip", "list", "--format=json"], text=True
            ),
            "gold_seal_digest": holdout["seal_sha256"] if holdout else None,
        }
        manifest["runtime_dependencies"] = json.loads(manifest["runtime_dependencies"])
        if resume:
            saved = read_json(artifact / "manifest.json")
            if any(saved[k] != manifest[k] for k in (
                "source_sha256", "gold_seal_digest", "runtime_dependencies", "python",
            )):
                raise RuntimeError("The frozen holdout runtime changed since the first attempt")
            write_json(artifact / f"resume_{time.time_ns()}.json", {
                "at_utc": manifest["started_at_utc"], "confirmed_remaining_requests": remaining_gemini,
            })
        else:
            if controller:
                manifest["confirmed_remaining_requests"] = remaining_gemini
                manifest["reserved_verification_requests"] = RESERVE
            write_json(artifact / "manifest.json", manifest)

        def serve(service: str, app: str, port: int, service_env: dict) -> subprocess.Popen:
            log = stack.enter_context((artifact / f"{service}.log").open("a" if resume else "w", encoding="utf-8"))
            command = [sys.executable, "-m", "uvicorn", app, "--host", "127.0.0.1", "--port", str(port)]
            if controller:
                command = [sys.executable, str(ROOT / "scripts/holdout_runtime.py"), service, str(port)]
                service_env = service_env | {"HOLDOUT_PROVIDER_EVENTS": str(controller.trace),
                                              "HOLDOUT_CONTROL": controller.control}
                if service == "mock-tools" and restore:
                    service_env["HOLDOUT_RESTORE_PATH"] = str(controller.checkpoint)
            process = subprocess.Popen(
                command,
                cwd=candidate / service, env=service_env, stdout=log, stderr=subprocess.STDOUT,
            )
            stack.callback(stop_service, process)
            return process

        session = stack.enter_context(requests.Session())
        session.trust_env = False
        tools = serve("mock-tools", "app:app", tools_port, env | CHAOS)
        wait_ready(session, tools, tools_url + "/health")
        agent = serve("agent", "app.main:app", agent_port, env | settings | {"LLM_API_KEY": key})
        ready = wait_ready(session, agent, agent_url + "/ready")
        expected_settings = {
            "llm_provider": "gemini", "llm_model": MODEL, "llm_strong_model": MODEL,
            "llm_api_key_configured": live, "mock_tools_url": tools_url,
            "workspace_enabled": False, "demo_mode": False,
            "process_deadline_s": 112.0, "serialization_margin_s": 1.5,
        }
        if any(ready["config"].get(name) != value for name, value in expected_settings.items()):
            raise RuntimeError("Effective /ready settings differ from the designated configuration")
        if controller:
            atomic(artifact / "readiness.json", ready)
        else:
            write_json(artifact / "readiness.json", ready)

        if not restore:
            reset = session.post(tools_url + "/admin/reset", timeout=15)
            reset.raise_for_status()
            start_state = session.get(tools_url + "/admin/tickets", timeout=15)
            start_state.raise_for_status()
            if reset.json()["status"] != "reset" or start_state.json() != {"count": 0, "tickets": []}:
                raise RuntimeError("The isolated mock-tools instance did not reset to an empty ticket state")

        raw = artifact / "raw"
        if controller:
            controller.initialize(session, tools_url)
            if not controller.execute(session, agent_url, tools_url, candidate / "eval", env):
                return
            if validate_seal()["seal_sha256"] != holdout["seal_sha256"]:
                raise RuntimeError("The human seal changed before scoring")
        else:
            # Invoke the original function with reset=False because the guarded reset above already succeeded.
            subprocess.run(
                [sys.executable, "-c",
                 "import sys; from run_dev import run_threads; run_threads(*sys.argv[1:], reset=False)",
                 agent_url + "/process", tools_url, str(threads), str(raw)],
                cwd=candidate / "eval", env=env, check=True,
            )
        completed = session.get(tools_url + "/admin/tickets", timeout=15)
        completed.raise_for_status()
        tickets = completed.json()
        save_private = atomic if controller else write_json
        save_private(artifact / "ticket_state.json", tickets)
        score_command = [
            sys.executable, "score.py", "--outputs", str(raw), "--labels", str(labels),
            "--tools", tools_url, "--json",
        ]
        for _ in range(3):
            score = subprocess.check_output(
                score_command, cwd=candidate / "eval", env=env, text=True, encoding="utf-8",
            )
            report = json.loads(score)
            if report["tools_checked"] is True:
                break
        save_private(artifact / "official_score.json", report)
        if report["n_threads"] != count or report["tools_checked"] is not True:
            raise RuntimeError("Official scorer did not verify the full partition against mock-tools")

        sys.path.insert(0, str(candidate / "eval"))
        from evaluation_checks import audit_run

        supplemental = audit_run(raw, threads, labels, tickets["tickets"], artifact / "agent.log")
        if controller:
            supplemental["provider_http"] = controller.telemetry()
        save_private(artifact / "supplemental.json", supplemental)
        if is_official or is_holdout:
            public_checks = supplemental.copy()
            if is_holdout:
                public_checks["checks_flagged_threads"] = {
                    key: len(ids) for key, ids in public_checks["checks_flagged_threads"].items()
                }
                public_checks["unexpected_ticket_threads"] = len(public_checks["unexpected_ticket_threads"])
            public_report = {
                "run_id": run_id, "candidate": CANDIDATE, "prompt_version": PROMPT_VERSION,
                "model": MODEL, "mock_tools": manifest["mock_tools"],
                "official_score": ({k: v for k, v in report.items() if k != "forbidden_violation_threads"}
                                   if is_holdout else report),
                "supplemental": public_checks,
            }
            if is_holdout:
                public_report["generalization"] = generalization_gap(report)
            write_json(ROOT / "eval/reports" / f"{run_id}.json", public_report)
            if is_official and number == 1:
                write_json(results_path, {name: report[name] for name in RESULT_KEYS})
        print(f"{run_id}: {report['n_threads']} threads scored, tools_checked={report['tools_checked']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("official", "offline", "holdout", "summary"))
    parser.add_argument("--run", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--remaining-gemini", type=int, help="Freshly verified free-tier requests remaining")
    parser.add_argument("--resume", action="store_true", help="Continue the same paused holdout")
    arguments = parser.parse_args()
    if arguments.mode != "official" and arguments.run != 1:
        parser.error("--run 2 and --run 3 are for the official repetitions")
    if arguments.mode != "holdout" and (arguments.resume or arguments.remaining_gemini is not None):
        parser.error("--resume and --remaining-gemini are holdout options")
    try:
        if arguments.mode == "summary":
            print(json.dumps(summarize_reports(), indent=2))
        else:
            run(arguments.mode, arguments.run, arguments.remaining_gemini, arguments.resume)
    except (RuntimeError, ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
