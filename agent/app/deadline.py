"""Monotonic end-to-end deadline and dynamic operation reservation primitives."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from app.exceptions import DeadlineExceededError

# Default per-operation worst-case reserve estimates (seconds).
# Note: 6 attempts at 3s mock-tools max delay + exponential backoff (~12.4s) = ~30.4s
# excluding network latency; reserving ~34s for mandatory create_ticket protects recovery
# while releasing immediately once create_ticket completes or when already skipped.
DEFAULT_CREATE_TICKET_RESERVE_S = 34.0
DEFAULT_BOOKING_CONFLICT_FALLBACK_RESERVE_S = 10.0
DEFAULT_SLOT_CHECK_RESERVE_S = 10.0
DEFAULT_CUSTOMER_LOOKUP_RESERVE_S = 10.0


@dataclass
class DeadlineBudget:
    """Tracks one monotonic wall-clock deadline with dynamic reservations per pending op.

    Normal fast executions are never stalled by reservations; reservations only gate
    admission of discretionary delays, retries, and optional secondary inference.
    """

    total_budget_s: float = 112.0
    serialization_margin_s: float = 1.5
    clock: Callable[[], float] = time.monotonic
    _started_at: float = field(init=False)
    _deadline_at: float = field(init=False)
    _pending_reserves: dict[str, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        if self.total_budget_s <= self.serialization_margin_s:
            raise ValueError("total_budget_s must exceed serialization_margin_s")
        self._started_at = self.clock()
        self._deadline_at = self._started_at + self.total_budget_s
        # Mandatory ticket creation is always pending at thread start.
        self._pending_reserves["create_ticket"] = DEFAULT_CREATE_TICKET_RESERVE_S

    @classmethod
    def start_for_thread(
        cls,
        *,
        total_budget_s: float = 112.0,
        serialization_margin_s: float = 1.5,
        expect_customer_lookup: bool = True,
        expect_slot_check: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> "DeadlineBudget":
        """Create a budget initialized with expected remaining operations."""
        budget = cls(
            total_budget_s=total_budget_s,
            serialization_margin_s=serialization_margin_s,
            clock=clock,
        )
        if expect_customer_lookup:
            budget.reserve_operation("customer_lookup", DEFAULT_CUSTOMER_LOOKUP_RESERVE_S)
        if expect_slot_check:
            budget.reserve_operation("slot_availability", DEFAULT_SLOT_CHECK_RESERVE_S)
            budget.reserve_operation(
                "booking_conflict_fallback", DEFAULT_BOOKING_CONFLICT_FALLBACK_RESERVE_S
            )
        return budget

    def elapsed_s(self) -> float:
        """Seconds elapsed since request start."""
        return max(0.0, self.clock() - self._started_at)

    def remaining_total_s(self) -> float:
        """Seconds left until absolute request deadline (never negative)."""
        return max(0.0, self._deadline_at - self.clock())

    def reserve_operation(self, op_name: str, reserve_s: float) -> None:
        """Register or update dynamic reserve for a still-pending mandatory operation."""
        if reserve_s < 0:
            raise ValueError("reserve_s must be non-negative")
        self._pending_reserves[op_name] = reserve_s

    def release_operation(self, op_name: str) -> None:
        """Release reserve immediately when an operation finishes or becomes unnecessary."""
        self._pending_reserves.pop(op_name, None)

    def reserved_tail_s(self, *, excluding: str | None = None) -> float:
        """Total time reserved for serialization plus pending operations."""
        op_sum = sum(
            val for name, val in self._pending_reserves.items() if name != excluding
        )
        return self.serialization_margin_s + op_sum

    def remaining_discretionary_s(self, *, for_operation: str | None = None) -> float:
        """Budget available for optional/discretionary work without starving pending ops."""
        return max(
            0.0,
            self.remaining_total_s() - self.reserved_tail_s(excluding=for_operation),
        )

    def can_run_optional_inference(self, min_required_s: float = 6.0) -> bool:
        """Allow optional secondary verification only when mandatory reserves stay safe."""
        return self.remaining_discretionary_s() >= min_required_s

    def can_admit_retry(
        self,
        estimated_wait_plus_call_s: float,
        *,
        mandatory: bool = False,
        operation_name: str | None = None,
    ) -> bool:
        """Admit a retry only if its expected duration fits within allowed headroom.

        Mandatory operations (e.g. create_ticket) may draw from their own reserve and
        only need to respect serialization margin + other pending ops; optional ops may
        draw only from discretionary budget.
        """
        if mandatory:
            available = self.remaining_total_s() - (
                self.serialization_margin_s
                + sum(
                    v
                    for k, v in self._pending_reserves.items()
                    if k != operation_name
                )
            )
        else:
            available = self.remaining_discretionary_s(for_operation=operation_name)
        return available >= estimated_wait_plus_call_s

    def clamp_timeout(
        self,
        requested_timeout_s: float,
        *,
        mandatory: bool = False,
        operation_name: str | None = None,
    ) -> float:
        """Clamp an outgoing HTTP timeout to available safe budget; raise if exhausted."""
        if mandatory:
            available = self.remaining_total_s() - self.serialization_margin_s
        else:
            available = self.remaining_discretionary_s(for_operation=operation_name)
        if available <= 0.05:
            raise DeadlineExceededError(
                f"Insufficient deadline budget ({available:.3f}s) for "
                f"{operation_name or 'operation'}"
            )
        return min(requested_timeout_s, available)
