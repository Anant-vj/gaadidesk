"""Separate synthetic tool authority with one durable inventory per demo session."""

from datetime import date as calendar_date
import re
from time import perf_counter

from sqlalchemy import select

from app.exceptions import MockToolsConflictError, MockToolsError, MockToolsUnavailableError
from app.tools.interface import (
    CreateTicketResponse, CustomerMatchList, SlotAvailability, SlotCheckResult,
)

from .catalog import customers
from .models import DemoSlot, DemoState, DemoTicket, ProcessingJob

WINDOWS = ("morning", "afternoon", "evening")
PROFILES = customers()


def _reg(value):
    return re.sub(r"[\s\-]", "", value).upper()


def _phone(value):
    number = re.sub(r"[\s\-]", "", value)
    return number if number.startswith("+") else "+" + number


class ScopedTools:
    def __init__(self, store, scope, generation, job_id=None, *, fault=None, profiles=PROFILES):
        self.store = store
        self.scope = scope
        self.generation = generation
        self.job_id = job_id
        self.fault = fault
        self.profiles = profiles

    def _bound(self, db):
        state = db.get(DemoState, self.scope)
        if not state or state.generation != self.generation:
            raise MockToolsUnavailableError("Demo tools no longer belong to this session generation.")
        if self.job_id:
            job = db.get(ProcessingJob, self.job_id)
            if not job or job.session_id != self.scope or job.generation != self.generation or job.status != "running":
                raise MockToolsUnavailableError("This demo job is no longer running.")
        return state

    async def lookup_by_phone(self, phone, *, budget=None, stats=None):
        self._record(stats)
        return next((profile for profile in self.profiles if _phone(phone) in profile.phones), None)

    async def lookup_by_reg_number(self, reg_number, *, budget=None, stats=None):
        self._record(stats)
        return next((p for p in self.profiles if any(_reg(v.reg_number) == _reg(reg_number) for v in p.vehicles)), None)

    async def lookup_by_name(self, name, *, budget=None, stats=None):
        self._record(stats)
        wanted = name.strip().casefold()
        return CustomerMatchList(matches=[p for p in self.profiles if wanted and wanted in p.name.casefold()][:5])

    @staticmethod
    def _record(stats, elapsed=0):
        if stats is not None:
            stats.attempts += 1
            stats.tool_latency_ms += elapsed

    async def check_slot_availability(self, date, window=None, *, budget=None, stats=None):
        self._record(stats)
        try:
            day = calendar_date.fromisoformat(date)
        except ValueError:
            raise MockToolsError("Invalid appointment date.") from None
        if window is not None and window not in WINDOWS:
            raise MockToolsError("Invalid appointment window.")
        with self.store.sessions() as db:
            self._bound(db)
            query = select(DemoSlot).where(DemoSlot.session_id == self.scope, DemoSlot.date == day.isoformat())
            if window:
                query = query.where(DemoSlot.window == window)
            slots = sorted(db.scalars(query), key=lambda slot: WINDOWS.index(slot.window))
            return SlotCheckResult(slots=[
                SlotAvailability(
                    slot_id=slot.slot_id, date=slot.date, window=slot.window,
                    available=slot.booked < slot.capacity, remaining=max(0, slot.capacity - slot.booked),
                ) for slot in slots
            ], reason=None if slots else ("closed_sunday" if day.weekday() == 6 else "out_of_range"))

    def _create_once(self, payload, key):
        mode = self.fault() if self.fault else None
        if mode == "before":
            raise MockToolsUnavailableError("Synthetic failure before ticket commit.")
        with self.store.atomic() as (db, _):
            state = self._bound(db)
            existing = db.get(DemoTicket, (self.scope, key))
            if not existing:
                existing = db.scalar(select(DemoTicket).where(
                    DemoTicket.session_id == self.scope, DemoTicket.thread_id == payload.thread_id,
                ))
            if existing:
                result = CreateTicketResponse(
                    ticket_id=existing.ticket_id, slot_id=existing.slot_id, status=existing.status,
                    idempotent_replay=True,
                )
            else:
                if payload.slot_id:
                    slot = db.get(DemoSlot, (self.scope, payload.slot_id))
                    if not slot:
                        raise MockToolsError("Unknown demo appointment slot.")
                    if slot.booked >= slot.capacity:
                        raise MockToolsConflictError("slot_full")
                    slot.booked += 1
                state.ticket_sequence += 1
                result = CreateTicketResponse(
                    ticket_id=f"GD-{state.ticket_sequence:04d}", slot_id=payload.slot_id,
                    status="booked" if payload.slot_id else "open",
                )
                db.add(DemoTicket(
                    session_id=self.scope, idempotency_key=key, thread_id=payload.thread_id,
                    ticket_id=result.ticket_id, slot_id=result.slot_id, status=result.status,
                ))
        if mode == "after":
            raise MockToolsUnavailableError("Synthetic failure after ticket commit.")
        return result

    async def create_ticket(self, payload, *, idempotency_key, budget=None, stats=None):
        for attempt in range(3):
            started = perf_counter()
            try:
                return self._create_once(payload, idempotency_key)
            except MockToolsUnavailableError:
                if stats is not None:
                    stats.http_503_count += 1
                if attempt == 2:
                    raise
                if stats is not None:
                    stats.retries += 1
            finally:
                self._record(stats, int((perf_counter() - started) * 1000))
