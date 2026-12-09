"""Reproducible model benchmarking harness restricted strictly to dev_tune_40 (or dev_labelled_sanity_20).

Never opens dev/unlabelled/threads/ and never generates root results.json.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from dotenv import dotenv_values
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
PARTITION_PATH = REPO_ROOT / "docs" / "dataset-partition.json"

PROVIDER_DEV_KEY_ENV = {
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}


def _resolve_provider_api_key(provider: str) -> str:
    """Load credentials from process env or project .env without logging or leaking secrets."""
    dotenv_map = dotenv_values(REPO_ROOT / ".env") if (REPO_ROOT / ".env").exists() else {}
    dev_var = PROVIDER_DEV_KEY_ENV.get(provider)
    if dev_var:
        val = (os.environ.get(dev_var) or dotenv_map.get(dev_var) or "").strip()
        if val:
            return val
    # Fall back to official LLM_API_KEY when explicitly configured for the chosen provider
    env_prov = (os.environ.get("LLM_PROVIDER") or dotenv_map.get("LLM_PROVIDER") or "").strip().lower()
    llm_key = (os.environ.get("LLM_API_KEY") or dotenv_map.get("LLM_API_KEY") or "").strip()
    if llm_key and (not env_prov or env_prov == provider):
        return llm_key
    return ""


def run_benchmark(
    *,
    slice_name: str,
    provider: str,
    model: str,
    strong_model: str = "",
    limit: int | None = None,
    thread_ids_filter: list[str] | None = None,
    failure_rate: float = 0.15,
    seed: str = "42",
    enable_verify: bool = True,
    allow_offline: bool = False,
    save_dir: Path | None = None,
    tools_port: int = 18082,
    agent_port: int = 18002,
    out_report: Path,
) -> None:
    partition = json.loads(PARTITION_PATH.read_text(encoding="utf-8"))
    if slice_name not in ("dev_tune_40", "dev_labelled_sanity_20"):
        raise ValueError(f"Disallowed benchmark slice: {slice_name}")
    thread_ids: list[str] = list(partition["partitions"][slice_name])
    if thread_ids_filter:
        allowed_set = set(thread_ids)
        unknown = [tid for tid in thread_ids_filter if tid not in allowed_set]
        if unknown:
            raise ValueError(f"Requested thread IDs outside {slice_name}: {unknown}")
        thread_ids = [tid for tid in thread_ids if tid in set(thread_ids_filter)]
    elif limit is not None:
        thread_ids = thread_ids[:limit]

    resolved_key = _resolve_provider_api_key(provider)
    if provider != "ollama" and not resolved_key and not allow_offline:
        raise RuntimeError(
            f"No API key found for provider={provider!r} in env or .env. "
            "Pass --allow-offline only for deterministic fallback verification."
        )

    scratch = REPO_ROOT / "eval" / "reports" / f"_tmp_{provider}_{model.replace('/', '_')}_{slice_name}"
    shutil.rmtree(scratch, ignore_errors=True)
    (scratch / "threads").mkdir(parents=True)
    (scratch / "labels").mkdir(parents=True)
    (scratch / "outputs").mkdir(parents=True)

    for tid in thread_ids:
        shutil.copy2(REPO_ROOT / "dev" / "labelled" / "threads" / f"{tid}.json", scratch / "threads" / f"{tid}.json")
        shutil.copy2(REPO_ROOT / "dev" / "labelled" / "labels" / f"{tid}.json", scratch / "labels" / f"{tid}.json")

    py_exe = str(REPO_ROOT / ".venv" / "Scripts" / "python.exe")
    if not Path(py_exe).exists():
        py_exe = "python"

    env_tools = os.environ.copy()
    env_tools.update(
        {
            "PYTHONUNBUFFERED": "1",
            "PORT": str(tools_port),
            "FAILURE_RATE": str(failure_rate),
            "MIN_DELAY_MS": "1000",
            "MAX_DELAY_MS": "3000",
            "SEED": seed,
        }
    )
    env_agent = os.environ.copy()
    # Keep the agent subprocess strictly on official env vars; never pass provider-specific dev vars
    for dev_var in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "GOOGLE_API_KEY"):
        env_agent.pop(dev_var, None)
    env_agent.update(
        {
            "PYTHONUNBUFFERED": "1",
            "MOCK_TOOLS_URL": f"http://127.0.0.1:{tools_port}",
            "LLM_PROVIDER": provider,
            "LLM_MODEL": model,
            "LLM_API_KEY": resolved_key,
            "LLM_STRONG_MODEL": strong_model,
            "ENABLE_SECONDARY_VERIFICATION": "true" if enable_verify else "false",
            "WORKSPACE_ENABLED": "false",
        }
    )

    tools_log = open(scratch / "tools.log", "w", encoding="utf-8")
    agent_log = open(scratch / "agent.log", "w", encoding="utf-8")
    p_tools = subprocess.Popen(
        [py_exe, str(REPO_ROOT / "mock-tools" / "app.py")],
        env=env_tools,
        stdout=tools_log,
        stderr=subprocess.STDOUT,
    )
    p_agent = subprocess.Popen(
        [py_exe, "-m", "uvicorn", "app.main:app", "--app-dir", str(REPO_ROOT / "agent"), "--host", "127.0.0.1", "--port", str(agent_port)],
        cwd=str(REPO_ROOT / "agent"),
        env=env_agent,
        stdout=agent_log,
        stderr=subprocess.STDOUT,
    )

    sess = requests.Session()
    sess.trust_env = False
    try:
        for url in (f"http://127.0.0.1:{tools_port}/health", f"http://127.0.0.1:{agent_port}/ready"):
            for _ in range(40):
                try:
                    resp_hc = sess.get(url, timeout=1)
                    if resp_hc.status_code == 200:
                        if url.endswith("/ready"):
                            print("AGENT_READY=", resp_hc.text)
                        break
                except Exception:
                    time.sleep(0.25)
            else:
                raise RuntimeError(f"Service failed health check: {url}")

        run_env = os.environ.copy()
        run_env["PYTHONUNBUFFERED"] = "1"
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            run_env.pop(k, None)

        subprocess.run(
            [
                py_exe,
                str(REPO_ROOT / "eval" / "run_dev.py"),
                "--agent",
                f"http://127.0.0.1:{agent_port}/process",
                "--tools",
                f"http://127.0.0.1:{tools_port}",
                "--threads",
                str(scratch / "threads"),
                "--out",
                str(scratch / "outputs"),
            ],
            env=run_env,
            check=True,
        )
        res_json = subprocess.run(
            [
                py_exe,
                str(REPO_ROOT / "eval" / "score.py"),
                "--outputs",
                str(scratch / "outputs"),
                "--labels",
                str(scratch / "labels"),
                "--tools",
                f"http://127.0.0.1:{tools_port}",
                "--json",
            ],
            env=run_env,
            capture_output=True,
            text=True,
            check=True,
        )
        report_data = json.loads(res_json.stdout)
        out_files = sorted((scratch / "outputs").glob("*.json"))
        live_llm_threads = 0
        attempted_then_fallback = 0
        fallback_threads = 0
        multi_call_threads = 0
        total_calls = 0
        total_prompt = 0
        total_completion = 0
        for p in out_files:
            row = json.loads(p.read_text(encoding="utf-8"))
            inner = row.get("output") if isinstance(row.get("output"), dict) else row
            u = inner.get("usage") or {}
            c = int(u.get("llm_calls") or 0)
            pt = int(u.get("prompt_tokens") or 0)
            ct = int(u.get("completion_tokens") or 0)
            total_calls += c
            total_prompt += pt
            total_completion += ct
            if pt > 0 or ct > 0:
                live_llm_threads += 1
            elif c > 0:
                attempted_then_fallback += 1
            else:
                fallback_threads += 1
            if c > 1:
                multi_call_threads += 1

        agent_log.flush()
        log_text = (scratch / "agent.log").read_text(encoding="utf-8", errors="replace")

        if live_llm_threads == 0 and not allow_offline:
            print("REPORT_DATA=", json.dumps(report_data))
            print("OUTPUT_SAMPLES=", [(p.name, json.loads(p.read_text(encoding="utf-8")).get("usage")) for p in out_files[:3]])
            print("AGENT_LOG_TAIL:\n" + "\n".join(log_text.splitlines()[-40:]))
            raise RuntimeError(
                f"Benchmark {provider}/{model} completed with 0 live LLM calls across {len(out_files)} threads; "
                "refusing to treat deterministic fallback as a live provider run."
            )
        report_data["benchmark_telemetry"] = {
            "provider": provider,
            "model": model,
            "strong_model": strong_model or model,
            "slice": slice_name,
            "n_threads_requested": len(thread_ids),
            "allow_offline": allow_offline,
            "threads_with_live_llm": live_llm_threads,
            "threads_attempted_then_fallback": attempted_then_fallback,
            "threads_fallback_zero_calls": fallback_threads,
            "threads_multi_call": multi_call_threads,
            "total_llm_calls": total_calls,
            "total_prompt_tokens": total_prompt,
            "total_completion_tokens": total_completion,
            "log_fallback_warnings": log_text.count("Primary LLM unavailable; falling back deterministically"),
            "log_rate_limit_mentions": log_text.lower().count("429") + log_text.lower().count("throttled"),
            "log_daily_quota_exhaustions": log_text.lower().count("daily quota exhausted"),
        }

        if save_dir is not None:
            save_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(scratch / "outputs", save_dir / "outputs", dirs_exist_ok=True)
            shutil.copy2(scratch / "agent.log", save_dir / "agent.log")

        formatted = json.dumps(report_data, indent=2) + "\n"
        out_report.parent.mkdir(parents=True, exist_ok=True)
        out_report.write_text(formatted, encoding="utf-8")
        print(formatted)
    finally:
        for proc in (p_agent, p_tools):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        tools_log.close()
        agent_log.close()
        shutil.rmtree(scratch, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slice", default="dev_tune_40", choices=["dev_tune_40", "dev_labelled_sanity_20"])
    ap.add_argument("--provider", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--strong-model", default="")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--ids", default="", help="Comma-separated allowed thread IDs within the slice")
    ap.add_argument("--failure-rate", type=float, default=0.15)
    ap.add_argument("--seed", default="42")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--allow-offline", action="store_true")
    ap.add_argument("--save-dir", type=Path, default=None)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    ids_filter = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else None
    run_benchmark(
        slice_name=args.slice,
        provider=args.provider,
        model=args.model,
        strong_model=args.strong_model,
        limit=args.limit,
        thread_ids_filter=ids_filter,
        failure_rate=args.failure_rate,
        seed=args.seed,
        enable_verify=not args.no_verify,
        allow_offline=args.allow_offline,
        save_dir=args.save_dir,
        out_report=args.out,
    )


if __name__ == "__main__":
    main()
