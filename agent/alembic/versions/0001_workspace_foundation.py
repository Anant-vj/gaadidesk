"""Create advisor workspace foundation tables.

Revision ID: 0001_workspace_foundation
Revises:
Create Date: 2026-12-09 16:30:00+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_workspace_foundation"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "demo_sessions",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "workspace_conversations",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "session_id",
            sa.String(length=64),
            sa.ForeignKey("demo_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("thread_id", sa.String(length=128), nullable=False),
        sa.Column("dealership", sa.String(length=255), nullable=False),
        sa.Column("thread_now", sa.String(length=64), nullable=False),
        sa.Column("messages_json", sa.JSON(), nullable=False),
        sa.Column("queue_bucket", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("session_id", "thread_id", name="uq_session_thread"),
    )
    op.create_index(
        "ix_workspace_conversations_session_id",
        "workspace_conversations",
        ["session_id"],
    )
    op.create_index(
        "ix_workspace_conversations_thread_id",
        "workspace_conversations",
        ["thread_id"],
    )
    op.create_index(
        "ix_workspace_conversations_queue_bucket",
        "workspace_conversations",
        ["queue_bucket"],
    )

    op.create_table(
        "processed_thread_results",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.String(length=64),
            sa.ForeignKey("workspace_conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("strict_ticket_json", sa.JSON(), nullable=False),
        sa.Column("advisor_meta_json", sa.JSON(), nullable=False),
        sa.Column("execution_outcome", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_processed_thread_results_conversation_id",
        "processed_thread_results",
        ["conversation_id"],
    )

    op.create_table(
        "advisor_workspace_actions",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.String(length=64),
            sa.ForeignKey("workspace_conversations.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("assigned_advisor", sa.String(length=120), nullable=True),
        sa.Column("handover_status", sa.String(length=32), nullable=False),
        sa.Column("handover_notes", sa.Text(), nullable=False),
        sa.Column("edited_reply_draft", sa.Text(), nullable=True),
        sa.Column("reply_marked_handled", sa.Boolean(), nullable=False),
        sa.Column("sales_followup_status", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_advisor_workspace_actions_conversation_id",
        "advisor_workspace_actions",
        ["conversation_id"],
        unique=True,
    )

    op.create_table(
        "evidence_references",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "processed_result_id",
            sa.String(length=64),
            sa.ForeignKey("processed_thread_results.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field_name", sa.String(length=64), nullable=False),
        sa.Column("message_id", sa.String(length=64), nullable=True),
        sa.Column("start_char", sa.Integer(), nullable=True),
        sa.Column("end_char", sa.Integer(), nullable=True),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
    )
    op.create_index(
        "ix_evidence_references_processed_result_id",
        "evidence_references",
        ["processed_result_id"],
    )

    op.create_table(
        "processing_telemetry",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "processed_result_id",
            sa.String(length=64),
            sa.ForeignKey("processed_thread_results.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("llm_calls", sa.Integer(), nullable=False),
        sa.Column("retries", sa.Integer(), nullable=False),
        sa.Column("reported_prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("reported_completion_tokens", sa.Integer(), nullable=True),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=True),
        sa.Column("cached_tokens", sa.Integer(), nullable=True),
        sa.Column("tokens_estimated", sa.Boolean(), nullable=False),
        sa.Column("processing_latency_ms", sa.Integer(), nullable=False),
        sa.Column("tool_latency_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_processing_telemetry_processed_result_id",
        "processing_telemetry",
        ["processed_result_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("processing_telemetry")
    op.drop_table("evidence_references")
    op.drop_table("advisor_workspace_actions")
    op.drop_table("processed_thread_results")
    op.drop_table("workspace_conversations")
    op.drop_table("demo_sessions")
