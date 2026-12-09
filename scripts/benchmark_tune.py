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

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
PARTITION_PATH = REPO_ROOT / "docs" / "dataset-partition.json"


def run_benchmark(
    *,
    slice_name: str,
    provider: str,
    model: str,
    strong_model: str = "",
    limit: int | None = None,
    failure_rate: float = 0.15,
    seed: str = "42",
    tools_port: int = 18082,
    agent_port: int = 18002,
    out_report: Path,
) -> None:
    partition = json.loads(PARTITION_PATH.read_text(encoding="utf-8"))
    if slice_name not in ("dev_tune_40", "dev_labelled_sanity_20"):
        raise ValueError(f"Disallowed benchmark slice: {slice_name}")
    thread_ids: list[str] = list(partition["partitions"][slice_name])
    if limit is not None:
        thread_ids = thread_ids[:limit]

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
    env_agent.update(
        {
            "PYTHONUNBUFFERED": "1",
            "MOCK_TOOLS_URL": f"http://127.0.0.1:{tools_port}",
            "LLM_PROVIDER": provider,
            "LLM_MODEL": model,
            "LLM_STRONG_MODEL": strong_model,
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
        env=env_agent,
        stdout=agent_log,
        stderr=subprocess.STDOUT,
    )

    sess = requests.Session()
    sess.trust_env = False
    try:
        for url in (f"http://127.0.0.1:{tools_port}/health", f"http://127.0.0.1:{agent_port}/health"):
            for _ in range(40):
                try:
                    if sess.get(url, timeout=1).status_code == 200:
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
        out_report.parent.mkdir(parents=True, exist_ok=True)
        out_report.write_text(res_json.stdout, encoding="utf-8")
        print(res_json.stdout)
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
    ap.add_argument("--failure-rate", type=float, default=0.15)
    ap.add_argument("--seed", default="42")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    run_benchmark(
        slice_name=args.slice,
        provider=args.provider,
        model=args.model,
        strong_model=args.strong_model,
        limit=args.limit,
        failure_rate=args.failure_rate,
        seed=args.seed,
        out_report=args.out,
    )


if __name__ == "__main__":
    main()
