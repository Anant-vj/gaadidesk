"""Unit tests for monotonic end-to-end deadline and dynamic operation reservations."""

from __future__ import annotations

import pytest

from app.deadline import (
    DEFAULT_BOOKING_CONFLICT_FALLBACK_RESERVE_S,
    DEFAULT_CREATE_TICKET_RESERVE_S,
    DEFAULT_CUSTOMER_LOOKUP_RESERVE_S,
    DEFAULT_SLOT_CHECK_RESERVE_S,
    DeadlineBudget,
)
from app.exceptions import DeadlineExceededError


class FakeClock:
    """Deterministic monotonic clock for testing deadline admission without sleeps."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_dynamic_reservations_release_when_operations_finish() -> None:
    clock = FakeClock()
    budget = DeadlineBudget.start_for_thread(
        total_budget_s=112.0,
        serialization_margin_s=1.5,
        expect_customer_lookup=True,
        expect_slot_check=True,
        clock=clock,
    )

    initial_reserved = (
        1.5
        + DEFAULT_CREATE_TICKET_RESERVE_S
        + DEFAULT_CUSTOMER_LOOKUP_RESERVE_S
        + DEFAULT_SLOT_CHECK_RESERVE_S
        + DEFAULT_BOOKING_CONFLICT_FALLBACK_RESERVE_S
    )
    assert budget.reserved_tail_s() == pytest.approx(initial_reserved)
    assert budget.remaining_discretionary_s() == pytest.approx(112.0 - initial_reserved)

    clock.advance(2.5)
    budget.release_operation("customer_lookup")
    assert budget.remaining_discretionary_s() == pytest.approx(
        (112.0 - 2.5)
        - (
            1.5
            + DEFAULT_CREATE_TICKET_RESERVE_S
            + DEFAULT_SLOT_CHECK_RESERVE_S
            + DEFAULT_BOOKING_CONFLICT_FALLBACK_RESERVE_S
        )
    )

    # Non-booking thread releases slot and booking fallback reservations immediately
    budget.release_operation("slot_availability")
    budget.release_operation("booking_conflict_fallback")
    assert budget.reserved_tail_s() == pytest.approx(1.5 + DEFAULT_CREATE_TICKET_RESERVE_S)


def test_optional_inference_cancelled_before_threatening_mandatory_ticket_creation() -> None:
    clock = FakeClock()
    budget = DeadlineBudget.start_for_thread(
        total_budget_s=60.0,
        serialization_margin_s=2.0,
        expect_customer_lookup=False,
        expect_slot_check=False,
        clock=clock,
    )

    # 60s total - 2s serialization - 34s create_ticket = 24s discretionary
    assert budget.can_run_optional_inference(min_required_s=8.0) is True

    # Simulate primary LLM taking 22s (leaving 38s total, only 2s discretionary)
    clock.advance(22.0)
    assert budget.can_run_optional_inference(min_required_s=6.0) is False

    # Mandatory create_ticket retry MUST still be admitted using its own 34s reserve!
    assert (
        budget.can_admit_retry(
            estimated_wait_plus_call_s=6.0,
            mandatory=True,
            operation_name="create_ticket",
        )
        is True
    )
    # Optional read retry is rejected
    assert (
        budget.can_admit_retry(
            estimated_wait_plus_call_s=6.0,
            mandatory=False,
            operation_name="slot_availability",
        )
        is False
    )


def test_clamp_timeout_protects_margin_and_raises_when_exhausted() -> None:
    clock = FakeClock()
    budget = DeadlineBudget.start_for_thread(
        total_budget_s=20.0,
        serialization_margin_s=1.5,
        expect_customer_lookup=False,
        clock=clock,
    )
    clock.advance(15.0)  # 5s left total -> 3.5s excluding serialization margin
    assert budget.clamp_timeout(10.0, mandatory=True, operation_name="create_ticket") == pytest.approx(
        3.5
    )

    clock.advance(3.48)
    with pytest.raises(DeadlineExceededError):
        budget.clamp_timeout(5.0, mandatory=True, operation_name="create_ticket")
