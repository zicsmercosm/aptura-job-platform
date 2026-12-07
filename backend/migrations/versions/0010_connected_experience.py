"""Connected expert and ops experience (PR #5): structured job descriptions, proposal guidance, account preferences,
assistant outcome metadata, and the versioned interview library with job/project interview requirements.
Additive only; legacy interview templates become published version 1 of a library definition.

Revision ID: 0010
Revises: 0009
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: Union[str, Sequence[str], None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.add_column("jobs", sa.Column("details", JSONB, nullable=False, server_default="{}"))
    op.add_column("proposal_forms", sa.Column("guidance", JSONB, nullable=False, server_default="{}"))
    op.add_column("users", sa.Column("preferences", JSONB, nullable=False, server_default="{}"))
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table("proposal_files",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("proposal_id", UUID, sa.ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_id", sa.String(40), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("storage_key", sa.String(400), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        *_ts())
    op.create_index("ix_proposal_files_proposal_id", "proposal_files", ["proposal_id"])

    op.create_table("assistant_events",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("audience", sa.String(8), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("restriction", sa.String(32)),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("classification", sa.String(32)),
        sa.Column("rule", sa.String(48)),
        sa.Column("prompt_version", sa.String(48)),
        sa.Column("provider", sa.String(16)),
        *_ts())
    op.create_index("ix_assistant_events_user_id", "assistant_events", ["user_id"])

    op.create_table("interview_definitions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("domain", sa.String(100)),
        sa.Column("competencies", postgresql.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("visibility", sa.String(16), nullable=False, server_default="invitation"),
        sa.Column("legacy_template_id", UUID, sa.ForeignKey("interview_templates.id")),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id")),
        *_ts())
    op.create_table("interview_versions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("definition_id", UUID, sa.ForeignKey("interview_definitions.id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("instructions", sa.Text, nullable=False, server_default=""),
        sa.Column("questions", JSONB, nullable=False, server_default="[]"),
        sa.Column("example_questions", JSONB, nullable=False, server_default="[]"),
        sa.Column("competencies", JSONB, nullable=False, server_default="[]"),  # pinned at publication
        sa.Column("rubric", JSONB, nullable=False, server_default="[]"),
        sa.Column("reviewer_guidance", sa.Text, nullable=False, server_default=""),
        sa.Column("answer_formats", postgresql.ARRAY(sa.String), nullable=False, server_default="{text,audio}"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="2"),
        sa.Column("validity_days", sa.Integer, nullable=False, server_default="365"),
        sa.Column("duration_minutes", sa.Integer),
        sa.Column("invitation_expiry_days", sa.Integer, nullable=False, server_default="7"),
        sa.Column("adaptive", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("max_followups", sa.Integer, nullable=False, server_default="0"),
        sa.Column("change_note", sa.Text, nullable=False, server_default=""),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("published_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id")),
        *_ts(),
        sa.UniqueConstraint("definition_id", "version", name="uq_interview_version"))
    op.create_index("ix_interview_versions_definition_id", "interview_versions", ["definition_id"])

    op.alter_column("interview_sessions", "template_id", nullable=True)
    op.add_column("interview_sessions", sa.Column("version_id", UUID, sa.ForeignKey("interview_versions.id")))
    op.create_index("ix_interview_sessions_version_id", "interview_sessions", ["version_id"])
    op.add_column("interview_sessions", sa.Column("attempt_no", sa.Integer, nullable=False, server_default="1"))
    op.add_column("interview_sessions", sa.Column("source", sa.String(16), nullable=False, server_default="invitation"))
    op.add_column("interview_sessions", sa.Column("membership_id", UUID, sa.ForeignKey("project_memberships.id")))
    op.add_column("interview_sessions", sa.Column("instructions", sa.Text, nullable=False, server_default=""))
    op.add_column("interview_sessions", sa.Column("rubric", JSONB))
    op.add_column("interview_sessions", sa.Column("deadline_at", sa.DateTime(timezone=True)))
    op.add_column("interview_sessions", sa.Column("timing", JSONB, nullable=False, server_default="{}"))
    op.add_column("interview_sessions", sa.Column("valid_until", sa.DateTime(timezone=True)))
    op.add_column("interview_sessions", sa.Column("voided_reason", sa.Text))

    op.create_table("interview_requirements",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("application_id", UUID, sa.ForeignKey("applications.id", ondelete="CASCADE")),
        sa.Column("membership_id", UUID, sa.ForeignKey("project_memberships.id", ondelete="CASCADE")),
        sa.Column("version_id", UUID, sa.ForeignKey("interview_versions.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("satisfying_session_id", UUID, sa.ForeignKey("interview_sessions.id")),
        sa.Column("carried_over", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("added_by_transition", sa.Boolean, nullable=False, server_default=sa.false()),
        *_ts(),
        sa.CheckConstraint("(application_id IS NULL) <> (membership_id IS NULL)", name="ck_interview_requirement_parent"))
    op.create_index("ix_interview_requirements_application_id", "interview_requirements", ["application_id"])
    op.create_index("ix_interview_requirements_membership_id", "interview_requirements", ["membership_id"])
    for parent, table in (("job", "jobs"), ("project", "projects")):
        op.create_table(f"{parent}_interviews",
            sa.Column("id", UUID, primary_key=True),
            sa.Column(f"{parent}_id", UUID, sa.ForeignKey(f"{table}.id", ondelete="CASCADE"), nullable=False),
            sa.Column("interview_version_id", UUID, sa.ForeignKey("interview_versions.id"), nullable=False),
            sa.Column("position", sa.Integer, nullable=False, server_default="0"),
            sa.UniqueConstraint(f"{parent}_id", "interview_version_id"))
        op.create_index(f"ix_{parent}_interviews_{parent}_id", f"{parent}_interviews", [f"{parent}_id"])

    # Legacy templates -> definition + published version 1 (invitation-only); sessions point at that version and
    # are numbered per expert and version in creation order. Question snapshots on sessions are untouched.
    op.execute("""
        INSERT INTO interview_definitions (id, name, description, visibility, legacy_template_id, created_by, created_at, updated_at)
        SELECT gen_random_uuid(), name, description, 'invitation', id, created_by, created_at, updated_at FROM interview_templates
    """)
    op.execute("""
        INSERT INTO interview_versions (id, definition_id, version, status, questions, published_at, published_by,
                                        created_by, change_note, created_at, updated_at)
        SELECT gen_random_uuid(), d.id, 1, 'published',
               -- version questions use reviewer_guidance; templates kept reviewer text in guidance
               COALESCE((SELECT jsonb_agg(CASE WHEN q ? 'guidance'
                                               THEN (q - 'guidance') || jsonb_build_object('reviewer_guidance', COALESCE(q->>'guidance', ''))
                                               ELSE q END ORDER BY o)
                         FROM jsonb_array_elements(t.questions) WITH ORDINALITY AS e(q, o)), '[]'::jsonb),
               t.created_at, t.created_by, t.created_by,
               'Migrated from an interview template', t.created_at, t.updated_at
        FROM interview_definitions d JOIN interview_templates t ON t.id = d.legacy_template_id
    """)
    op.execute("""
        UPDATE interview_sessions s SET version_id = v.id
        FROM interview_definitions d JOIN interview_versions v ON v.definition_id = d.id AND v.version = 1
        WHERE d.legacy_template_id = s.template_id
    """)
    op.execute("""
        UPDATE interview_sessions s SET attempt_no = n.rn FROM (
            SELECT id, row_number() OVER (PARTITION BY expert_id, version_id ORDER BY created_at) AS rn FROM interview_sessions
        ) n WHERE n.id = s.id
    """)
    op.execute("""
        UPDATE interview_sessions SET valid_until = decided_at + interval '365 days'
        WHERE status = 'decided' AND outcome = 'passed' AND decided_at IS NOT NULL
    """)


def downgrade() -> None:
    # Sessions started from the library (no template) can't exist without it. Refuse to delete them unless the operator
    # has taken a backup and opted in; see docs/ARCHITECTURE_NOTE.md (Migrations) for the restore procedure.
    import os

    # Anything written after the upgrade that this downgrade would destroy (0010's own backfill writes none of these
    # except version 1 of each legacy template): proposal uploads, requirements and library content all need opt-in.
    checks = {
        "interview session(s) started from the interview library": "SELECT count(*) FROM interview_sessions WHERE template_id IS NULL",
        "proposal upload(s)": "SELECT count(*) FROM proposal_files",
        "restricted-assistant event record(s)": "SELECT count(*) FROM assistant_events",
        "structured job description(s)": "SELECT count(*) FROM jobs WHERE details <> '{}'::jsonb",
        "proposal guidance record(s)": "SELECT count(*) FROM proposal_forms WHERE guidance <> '{}'::jsonb",
        "account preference record(s)": "SELECT count(*) FROM users WHERE preferences <> '{}'::jsonb",
        "interview requirement(s)": "SELECT count(*) FROM interview_requirements",
        "job interview link(s)": "SELECT count(*) FROM job_interviews",
        "project interview link(s)": "SELECT count(*) FROM project_interviews",
        "library interview version(s)": "SELECT count(*) FROM interview_versions v JOIN interview_definitions d "
                                         "ON d.id = v.definition_id WHERE d.legacy_template_id IS NULL OR v.version > 1",
    }
    bind = op.get_bind()
    found = [f"{n} {label}" for label, q in checks.items() if (n := bind.execute(sa.text(q)).scalar())]
    if found and os.environ.get("APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(f"This downgrade would delete {', '.join(found)}. Back up the database (and the proposal "
                           "files in object storage), then rerun with APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE=1.")
    for parent in ("project", "job"):
        op.drop_table(f"{parent}_interviews")
    op.drop_table("interview_requirements")
    for col in ("voided_reason", "valid_until", "timing", "deadline_at", "rubric", "instructions", "membership_id",
                "source", "attempt_no"):
        op.drop_column("interview_sessions", col)
    op.drop_index("ix_interview_sessions_version_id", "interview_sessions")
    op.drop_column("interview_sessions", "version_id")
    # Sessions created from the library have no template; they cannot be kept once the library is removed.
    op.execute("DELETE FROM interview_audio WHERE session_id IN (SELECT id FROM interview_sessions WHERE template_id IS NULL)")
    op.execute("DELETE FROM interview_sessions WHERE template_id IS NULL")
    op.alter_column("interview_sessions", "template_id", nullable=False)
    op.drop_table("interview_versions")
    op.drop_table("interview_definitions")
    op.drop_table("assistant_events")
    op.drop_table("proposal_files")
    op.drop_column("users", "password_changed_at")
    op.drop_column("users", "preferences")
    op.drop_column("proposal_forms", "guidance")
    op.drop_column("jobs", "details")
