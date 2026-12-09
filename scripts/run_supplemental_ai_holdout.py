"""Execute the frozen candidate once against blinded, sealed AI reference annotations.

Reuses the unmodified frozen candidate archive, isolated loopback runtime,
checkpoint controller, official Trackaroo evaluator (`eval/run_dev.py` and
`eval/score.py`), and supplemental audit checks without touching `results.json`
or Official Run 1 artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

import requests

from ai_holdout_reference import AI_LABELS, THREADS, validate_ai_seal
from benchmark_tune import _resolve_provider_api_key
from evaluate_frozen import (
    ARCHIVE_MANIFEST_SHA256,
    CANDIDATE,
    CHAOS,
    MODEL,
    PROMPT_VERSION,
    RESULT_KEYS,
    ROOT,
    check_gemini_transport,
    export_candidate,
    generalization_gap,
    read_json,
    reserve_ports,
    stop_service,
    wait_ready,
    write_json,
)
from holdout_control import HoldoutControl, RESERVE, atomic


def run_supplemental_holdout(*, remaining_gemini: int, resume: bool = False) -> None:
    run_id = "holdout_ai_ref_01"
    artifact = ROOT / "eval" / "outputs" / run_id
    report_path = ROOT / "eval/reports" / f"{run_id}.json"
    results_path = ROOT / "results.json"
    official_r1 = ROOT / "eval/reports/official_run_01.json"

    if not results_path.is_file() or not official_r1.is_file():
        raise RuntimeError("Official Run 1 artifacts must remain intact before supplemental holdout")
    if report_path.exists():
        raise RuntimeError(f"Supplemental holdout report already exists: {report_path}")
    if artifact.exists() and not resume:
        raise RuntimeError(f"Run directory already exists: {artifact} (pass --resume to continue)")
    if resume and not artifact.is_dir():
        raise RuntimeError(f"Cannot resume without existing artifact directory: {artifact}")
    if not RESERVE <= remaining_gemini <= 500:
        raise RuntimeError(
            f"--remaining-gemini must protect the {RESERVE}-request reserve and be <= 500"
        )

    seal = validate_ai_seal()
    key = _resolve_provider_api_key("gemini")
    if not key:
        raise RuntimeError("GEMINI_API_KEY / LLM_API_KEY not configured for frozen evaluation")
    check_gemini_transport()

    with ExitStack() as stack:
        candidate = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="trackaroo-frozen-")))
        hashes = export_candidate(candidate)
        hash_manifest = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if hashlib.sha256(hash_manifest).hexdigest() != ARCHIVE_MANIFEST_SHA256:
            raise RuntimeError("Frozen archive hash mismatch against ARCHIVE_MANIFEST_SHA256")

        expected_ids = {f"D{i:03d}" for i in range(61, 101)}
        if {p.stem for p in THREADS.glob("*.json")} != expected_ids:
            raise RuntimeError("Unlabelled thread set differs from D061-D100")
        if {p.stem for p in AI_LABELS.glob("*.json")} != expected_ids:
            raise RuntimeError("AI reference label set differs from D061-D100")

        artifact.mkdir(parents=True, exist_ok=resume)
        lock = artifact / "active.lock"
        with lock.open("x", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        stack.callback(lock.unlink)

        controller = HoldoutControl(artifact, THREADS, seal, remaining_gemini, key, resume)
        restore = controller.state["tools"] is not None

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
        base_env = os.environ.copy()
        excluded = {
            "SEED",
            "PYTHONPATH",
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "GOOGLE_API_KEY",
            "OPENROUTER_API_KEY",
            "LLM_API_KEY",
        }
        env = {k: v for k, v in base_env.items() if k.upper() not in excluded}
        env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1", NO_PROXY="127.0.0.1,localhost")

        manifest = {
            "run_id": run_id,
            "evaluation_type": "supplemental_blinded_ai_reference_holdout",
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "candidate": CANDIDATE,
            "source_sha256": hashes,
            "prompt_version": PROMPT_VERSION,
            "role": "supplemental blinded AI-reference holdout (never replaces results.json)",
            "configured_for_live_inference": True,
            "runtime_settings": settings,
            "effective_strong_model": MODEL,
            "cross_provider_fallback": False,
            "mock_tools": CHAOS | {"SEED": None},
            "python": sys.version,
            "runtime_dependencies": json.loads(
                subprocess.check_output([sys.executable, "-m", "pip", "list", "--format=json"], text=True)
            ),
            "ai_seal_digest": seal["seal_sha256"],
            "annotation_provenance": {
                "annotation_methodology": seal["annotation_methodology"],
                "annotation_provider": seal["annotation_provider"],
                "annotation_model_pass1": seal["annotation_model_pass1"],
                "annotation_model_pass2": seal["annotation_model_pass2"],
                "human_authored": seal["human_authored"],
                "predictions_unseen": seal["predictions_unseen"],
                "human_review_performed": seal["human_review_performed"],
                "context_isolation": seal["context_isolation"],
                "annotation_instructions_sha256": seal["annotation_instructions_sha256"],
            },
            "confirmed_remaining_requests": remaining_gemini,
            "reserved_verification_requests": RESERVE,
        }
        if resume:
            saved = read_json(artifact / "manifest.json")
            for k in ("source_sha256", "ai_seal_digest", "runtime_dependencies", "python"):
                if saved[k] != manifest[k]:
                    raise RuntimeError(f"Frozen runtime mismatch on --resume for key: {k}")
            write_json(
                artifact / f"resume_{time.time_ns()}.json",
                {
                    "at_utc": manifest["started_at_utc"],
                    "confirmed_remaining_requests": remaining_gemini,
                },
            )
        else:
            write_json(artifact / "manifest.json", manifest)

        def serve(service: str, port: int, service_env: dict) -> subprocess.Popen:
            log = stack.enter_context(
                (artifact / f"{service}.log").open("a" if resume else "w", encoding="utf-8")
            )
            command = [sys.executable, str(ROOT / "scripts/holdout_runtime.py"), service, str(port)]
            s_env = service_env | {
                "HOLDOUT_PROVIDER_EVENTS": str(controller.trace),
                "HOLDOUT_CONTROL": controller.control,
            }
            if service == "mock-tools" and restore:
                s_env["HOLDOUT_RESTORE_PATH"] = str(controller.checkpoint)
            proc = subprocess.Popen(
                command, cwd=candidate / service, env=s_env, stdout=log, stderr=subprocess.STDOUT
            )
            stack.callback(stop_service, proc)
            return proc

        session = stack.enter_context(requests.Session())
        session.trust_env = False
        tools = serve("mock-tools", tools_port, env | CHAOS)
        wait_ready(session, tools, tools_url + "/health")
        agent = serve("agent", agent_port, env | settings | {"LLM_API_KEY": key})
        ready = wait_ready(session, agent, agent_url + "/ready")
        expected_settings = {
            "llm_provider": "gemini",
            "llm_model": MODEL,
            "llm_strong_model": MODEL,
            "llm_api_key_configured": True,
            "mock_tools_url": tools_url,
            "workspace_enabled": False,
            "demo_mode": False,
            "process_deadline_s": 112.0,
            "serialization_margin_s": 1.5,
        }
        if any(ready["config"].get(name) != value for name, value in expected_settings.items()):
            raise RuntimeError("Effective /ready settings differ from frozen grading configuration")
        atomic(artifact / "readiness.json", ready)

        if not restore:
            reset = session.post(tools_url + "/admin/reset", timeout=15)
            reset.raise_for_status()
            start_state = session.get(tools_url + "/admin/tickets", timeout=15)
            start_state.raise_for_status()
            if reset.json()["status"] != "reset" or start_state.json() != {"count": 0, "tickets": []}:
                raise RuntimeError("Isolated mock-tools instance failed clean reset")

        controller.initialize(session, tools_url)
        if not controller.execute(session, agent_url, tools_url, candidate / "eval", env):
            return
        if validate_ai_seal()["seal_sha256"] != seal["seal_sha256"]:
            raise RuntimeError("AI reference seal changed before final scoring")

        completed = session.get(tools_url + "/admin/tickets", timeout=15)
        completed.raise_for_status()
        tickets = completed.json()
        atomic(artifact / "ticket_state.json", tickets)

        score_cmd = [
            sys.executable,
            "score.py",
            "--outputs",
            str(controller.raw),
            "--labels",
            str(AI_LABELS),
            "--tools",
            tools_url,
            "--json",
        ]
        report = None
        for _ in range(3):
            raw_score = subprocess.check_output(
                score_cmd, cwd=candidate / "eval", env=env, text=True, encoding="utf-8"
            )
            report = json.loads(raw_score)
            if report["tools_checked"] is True:
                break
        assert report is not None
        atomic(artifact / "official_score.json", report)
        if report["n_threads"] != 40 or report["tools_checked"] is not True:
            raise RuntimeError("Official scorer did not verify all 40 holdout threads against mock-tools")

        sys.path.insert(0, str(candidate / "eval"))
        from evaluation_checks import audit_run

        supplemental = audit_run(controller.raw, THREADS, AI_LABELS, tickets["tickets"], artifact / "agent.log")
        supplemental["provider_http"] = controller.telemetry()
        atomic(artifact / "supplemental.json", supplemental)

        public_checks = supplemental.copy()
        public_checks["checks_flagged_threads"] = {
            k: len(ids) for k, ids in public_checks["checks_flagged_threads"].items()
        }
        public_checks["unexpected_ticket_threads"] = len(public_checks["unexpected_ticket_threads"])
        public_report = {
            "run_id": run_id,
            "evaluation_type": "supplemental_blinded_ai_reference_holdout",
            "ground_truth_status": "ai_generated_reference_not_human_verified",
            "candidate": CANDIDATE,
            "prompt_version": PROMPT_VERSION,
            "model": MODEL,
            "mock_tools": manifest["mock_tools"],
            "annotation_provenance": manifest["annotation_provenance"]
            | {
                "ai_seal_sha256": seal["seal_sha256"],
                "pass2_reviewed_threads_count": len(seal.get("pass2_reviewed_threads", [])),
                "consumed_slots_total": seal.get("consumed_slots_total", {}),
            },
            "official_score": {k: v for k, v in report.items() if k != "forbidden_violation_threads"},
            "supplemental": public_checks,
            "generalization": generalization_gap(report),
        }
        write_json(report_path, public_report)
        print(
            f"{run_id}: {report['n_threads']} threads scored vs AI reference, "
            f"intent_f1={report['intent_f1']:.4f}, field_accuracy={report['field_accuracy']:.4f}, "
            f"tools_checked={report['tools_checked']}"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--remaining-gemini", required=True, type=int)
    p.add_argument("--resume", action="store_true")
    args = p.parse_args()
    try:
        run_supplemental_holdout(remaining_gemini=args.remaining_gemini, resume=args.resume)
    except (RuntimeError, ValueError, OSError) as exc:
        p.exit(1, f"{exc}\n")
