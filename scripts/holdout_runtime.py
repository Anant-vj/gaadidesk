"""Launch the frozen services with local-only holdout checkpoint and telemetry observers."""

import hmac
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn


def instrument_agent():
    from app.main import app

    original_lifespan = app.router.lifespan_context
    events_path = Path(os.environ["HOLDOUT_PROVIDER_EVENTS"])

    def event(record):
        with events_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record) + "\n")

    async def requested(request):
        event({"event": "request"})

    async def responded(response):
        event({"event": "response", "status": response.status_code})

    @asynccontextmanager
    async def lifespan(application):
        async with original_lifespan(application):
            adapter = application.state.container.llm_adapter
            if adapter is None or adapter._max_retries != 3:
                raise RuntimeError("The frozen holdout adapter or attempt bound differs from the protocol")
            adapter._client.event_hooks["request"].append(requested)
            adapter._client.event_hooks["response"].append(responded)
            yield

    app.router.lifespan_context = lifespan
    return app


def instrument_tools():
    import app as tools
    from fastapi import Header, HTTPException

    restore_path = os.environ.get("HOLDOUT_RESTORE_PATH")
    if restore_path:
        state = json.loads(Path(restore_path).read_text(encoding="utf-8"))["tools"]
        tools.SLOTS.update(state["slots"])
        tools.TICKETS.extend(state["tickets"])
        tools.IDEM.update(state["idempotency"])
        tools._counter["n"] = state["ticket_counter"]
        version, values, gaussian = state["random_state"]
        tools.cfg.rng.setstate((version, tuple(values), gaussian))

    @tools.app.get("/__holdout_checkpoint", include_in_schema=False)
    async def checkpoint(x_holdout_control: str = Header(default="")):
        if not hmac.compare_digest(x_holdout_control, os.environ["HOLDOUT_CONTROL"]):
            raise HTTPException(status_code=404)
        return {
            "slots": tools.SLOTS,
            "tickets": tools.TICKETS,
            "idempotency": tools.IDEM,
            "ticket_counter": tools._counter["n"],
            "random_state": tools.cfg.rng.getstate(),
        }

    return tools.app


if __name__ == "__main__":
    service, port = sys.argv[1:]
    sys.path.insert(0, str(Path.cwd()))
    app = instrument_agent() if service == "agent" else instrument_tools()
    uvicorn.run(app, host="127.0.0.1", port=int(port), access_log=True)
