"""Project-scoped operations (PR 6).

* ops_project_assignments / ops_permissions: which projects an ops user manages, and delegated platform tasks.
  No existing ops user is granted anything here: demo accounts get explicit synthetic assignments from the seeder.
* project_id on notifications, audit_events, support_requests and expert_notes, so they can be scoped. Existing audit
  rows are backfilled from the records they describe; rows that can't be resolved stay platform-level (admin only).
* Staffing interest: opportunity fields on staffing_requests and a staffing_interests table (kept apart from
  allocations and reservations).
* Compliance workspace: approved policy templates, project policy drafts and custom policy requests; published
  project policies record which templates and workflows they cover.

Additive and reversible.

Revision ID: 0013
Revises: 0012
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0013"
down_revision: Union[str, Sequence[str], None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = pg.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def _stamps():
    return [sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "ops_project_assignments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("role", sa.String(32), nullable=False, server_default="manager"),
        sa.Column("granted_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("granted_at", TS, nullable=False),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("revoked_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("revoked_at", TS),
        sa.Column("revoke_reason", sa.Text),
        *_stamps(),
    )
    op.create_index("uq_active_ops_assignment", "ops_project_assignments", ["user_id", "project_id"], unique=True,
                    postgresql_where=sa.text("revoked_at IS NULL"))
    op.create_table(
        "ops_permissions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("permission", sa.String(48), nullable=False),
        sa.Column("granted_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("granted_at", TS, nullable=False),
        sa.Column("revoked_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("revoked_at", TS),
        *_stamps(),
    )
    op.create_index("uq_active_ops_permission", "ops_permissions", ["user_id", "permission"], unique=True,
                    postgresql_where=sa.text("revoked_at IS NULL"))

    for table in ("notifications", "audit_events", "support_requests", "expert_notes"):
        op.add_column(table, sa.Column("project_id", UUID, nullable=True))
        op.create_index(f"ix_{table}_project_id", table, ["project_id"])

    # Backfill audit history: the project of the record each event describes (no FK: a project could be removed).
    backfill = {
        "project": "SELECT id FROM projects WHERE id = a.entity_id",
        "membership": "SELECT project_id FROM project_memberships WHERE id = a.entity_id",
        "job": "SELECT project_id FROM jobs WHERE id = a.entity_id",
        "application": "SELECT j.project_id FROM applications x JOIN jobs j ON j.id = x.job_id WHERE x.id = a.entity_id",
        "staffing_request": "SELECT project_id FROM staffing_requests WHERE id = a.entity_id",
        "allocation_reservation": "SELECT r.project_id FROM allocation_reservations x JOIN staffing_requests r "
                                  "ON r.id = x.staffing_request_id WHERE x.id = a.entity_id",
        "work_record": "SELECT project_id FROM work_records WHERE id = a.entity_id",
        "proposal": "SELECT project_id FROM proposals WHERE id = a.entity_id",
        "proposal_form": "SELECT project_id FROM proposal_forms WHERE id = a.entity_id",
        "project_resource": "SELECT project_id FROM project_resources WHERE id = a.entity_id",
        "project_policy": "SELECT project_id FROM project_policies WHERE id = a.entity_id",
        "performance_feedback": "SELECT project_id FROM performance_feedback WHERE id = a.entity_id",
    }
    for entity_type, sub in backfill.items():
        op.execute(f"UPDATE audit_events a SET project_id = ({sub}) WHERE a.entity_type = '{entity_type}' "
                   "AND a.project_id IS NULL")
    op.execute("UPDATE support_requests SET project_id = (context->>'project_id')::uuid WHERE project_id IS NULL "
               "AND context->>'project_id' ~ '^[0-9a-fA-F-]{36}$' "
               "AND EXISTS (SELECT 1 FROM projects p WHERE p.id::text = support_requests.context->>'project_id')")

    # Staffing opportunities: what non-members may be told, and the advertised (indicative) rate.
    op.add_column("staffing_requests", sa.Column("opportunity_title", sa.String(160)))
    op.add_column("staffing_requests", sa.Column("opportunity_summary", sa.Text))
    op.add_column("staffing_requests", sa.Column("advertised_rate", sa.Numeric(10, 2)))
    op.add_column("staffing_requests", sa.Column("advertised_currency", sa.String(3)))
    op.add_column("staffing_requests", sa.Column("rate_unit", sa.String(16)))
    op.add_column("staffing_requests", sa.Column("response_deadline", TS))
    op.create_table(
        "staffing_interests",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("staffing_request_id", UUID, sa.ForeignKey("staffing_requests.id"), nullable=False, index=True),
        sa.Column("expert_id", UUID, sa.ForeignKey("expert_profiles.id"), nullable=False, index=True),
        sa.Column("week_start", sa.Date, nullable=False),
        sa.Column("cohort", sa.String(24), nullable=False),
        sa.Column("membership_id", UUID, sa.ForeignKey("project_memberships.id")),
        sa.Column("status", sa.String(24), nullable=False, server_default="awaiting_response"),
        sa.Column("interested_minutes", sa.Integer),
        sa.Column("confirmed_total_minutes", sa.Integer),
        sa.Column("rate", sa.Numeric(10, 2)),
        sa.Column("currency", sa.String(3)),
        sa.Column("rate_unit", sa.String(16)),
        sa.Column("rate_basis", sa.String(24)),
        sa.Column("targeted_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("notified_at", TS),
        sa.Column("responded_at", TS),
        sa.Column("status_changed_at", TS),
        sa.Column("reservation_id", UUID, sa.ForeignKey("allocation_reservations.id")),
        sa.Column("history", pg.JSONB, nullable=False, server_default="[]"),
        *_stamps(),
        sa.UniqueConstraint("staffing_request_id", "expert_id", "week_start", name="uq_staffing_interest"),
    )

    op.create_table(
        "policy_templates",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="CASCADE")),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("summary", sa.Text, nullable=False, server_default=""),
        sa.Column("explanation", sa.Text, nullable=False, server_default=""),
        sa.Column("rules", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("declarations", pg.JSONB, nullable=False, server_default="[]"),
        sa.Column("applies_to", pg.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("recommended_for", pg.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("approved_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("approved_at", TS),
        *_stamps(),
        sa.UniqueConstraint("key", "version", name="uq_policy_template_version"),
    )
    op.create_table(
        "project_policy_drafts",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("based_on_version", sa.Integer),
        sa.Column("template_ids", pg.ARRAY(UUID), nullable=False, server_default="{}"),
        sa.Column("applies_to", pg.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("published_policy_id", UUID, sa.ForeignKey("project_policies.id")),
        *_stamps(),
    )
    op.create_table(
        "policy_requests",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("requested_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("rationale", sa.Text, nullable=False, server_default=""),
        sa.Column("rules", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("declarations", pg.JSONB, nullable=False, server_default="[]"),
        sa.Column("applies_to", pg.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("ai_drafted", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", UUID, sa.ForeignKey("users.id")),
        sa.Column("reviewed_at", TS),
        sa.Column("review_note", sa.Text),
        sa.Column("template_id", UUID, sa.ForeignKey("policy_templates.id")),
        *_stamps(),
    )
    op.add_column("project_policies", sa.Column("template_ids", pg.ARRAY(UUID), nullable=False, server_default="{}"))
    op.add_column("project_policies", sa.Column("applies_to", pg.ARRAY(sa.String), nullable=False,
                                                server_default="{proposals,assessments,interviews,onboarding,staffing}"))
    op.add_column("project_policies", sa.Column("published_at", TS))
    op.execute("UPDATE project_policies SET published_at = created_at WHERE published_at IS NULL")


def downgrade() -> None:
    # Ops project assignments, delegated permissions (with their history), project ids on audit events and staffing
    # responses can't be recreated by upgrading again. The supported rollback (docs/PROJECT_SCOPE.md) keeps the schema;
    # dropping it needs a backup and an explicit opt-in.
    import os

    checks = {
        "ops project assignment(s)": "SELECT count(*) FROM ops_project_assignments",
        "delegated ops permission(s)": "SELECT count(*) FROM ops_permissions",
        "audit event(s) with a project": "SELECT count(*) FROM audit_events WHERE project_id IS NOT NULL",
        "staffing response(s)": "SELECT count(*) FROM staffing_interests",
        "project policy draft(s) or request(s)": "SELECT (SELECT count(*) FROM project_policy_drafts) + (SELECT count(*) FROM policy_requests)",
    }
    bind = op.get_bind()
    found = [f"{n} {label}" for label, q in checks.items() if (n := bind.execute(sa.text(q)).scalar())]
    if found and os.environ.get("APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(f"This downgrade would delete {', '.join(found)}. Use the application rollback in "
                           "docs/PROJECT_SCOPE.md instead (it keeps the schema); to drop it anyway, back up the database, "
                           "then rerun with APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE=1.")
    for col in ("published_at", "applies_to", "template_ids"):
        op.drop_column("project_policies", col)
    op.drop_table("policy_requests")
    op.drop_table("project_policy_drafts")
    op.drop_table("policy_templates")
    op.drop_table("staffing_interests")
    for col in ("response_deadline", "rate_unit", "advertised_currency", "advertised_rate", "opportunity_summary",
                "opportunity_title"):
        op.drop_column("staffing_requests", col)
    for table in ("expert_notes", "support_requests", "audit_events", "notifications"):
        op.drop_index(f"ix_{table}_project_id", table_name=table)
        op.drop_column(table, "project_id")
    op.drop_index("uq_active_ops_permission", table_name="ops_permissions")
    op.drop_table("ops_permissions")
    op.drop_index("uq_active_ops_assignment", table_name="ops_project_assignments")
    op.drop_table("ops_project_assignments")
