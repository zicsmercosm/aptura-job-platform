import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://app:app@localhost:5432/expert_sourcing_test")
os.environ["STORAGE_BACKEND"] = "local"
os.environ["LOCAL_STORAGE_DIR"] = "/tmp/expert-sourcing-test-files"
os.environ["AI_PROVIDER"] = "fixture"
os.environ["QUEUE_BACKEND"] = "db"

import pymupdf  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core import clock  # noqa: E402
from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.access.models import OpsPermission  # noqa: E402
from app.modules.access.scope import PERMISSIONS  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.experts.models import Skill  # noqa: E402
from app.modules.onboarding.service import publish_msa  # noqa: E402
from app.workers.main import run_db_once  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated():
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "migrations"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def clean_db(migrated):
    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    clock.set_now(None)
    with SessionLocal() as db:
        ops = User(email="ops@test.dev", password_hash=hash_password("password123"), full_name="Olivia Ops")
        ops.roles.append(UserRole(role="ops"))
        db.add(ops)
        db.flush()
        # The default test operator is an ordinary ops user (not an admin) holding every delegated platform permission,
        # so it can create projects (and is assigned to the ones it creates) and manage shared resources. Scoped,
        # undelegated ops users are created explicitly by the project-scope tests.
        for perm in PERMISSIONS:
            db.add(OpsPermission(user_id=ops.id, permission=perm, granted_at=clock.now()))
        for name, aliases in [("Python", ["py"]), ("SQL", []), ("Clinical medicine", ["medicine"]), ("RLHF", []), ("React", ["react.js"])]:
            db.add(Skill(name=name, aliases=aliases))
        db.flush()
        publish_msa(db, "Master Services Agreement", "These are the terms of the master services agreement. " * 5, ops)
        db.commit()
    yield


class Api:
    def __init__(self):
        self.c = TestClient(app)
        self.c.headers["X-Requested-With"] = "fetch"

    def __getattr__(self, name):
        return getattr(self.c, name)

    def ok(self, method: str, url: str, status: int | None = None, **kw):
        r = self.c.request(method, url, **kw)
        expected = status or (200 if method == "GET" else r.status_code if r.status_code < 300 else 200)
        assert r.status_code == expected, f"{method} {url} -> {r.status_code}: {r.text}"
        return r.json() if r.content else None


@pytest.fixture
def ops():
    a = Api()
    a.ok("POST", "/api/v1/auth/login", json={"email": "ops@test.dev", "password": "password123"})
    return a


def make_expert(email="ada@test.dev", name="Ada Lovelace") -> Api:
    a = Api()
    a.ok("POST", "/api/v1/auth/register", 201, json={"email": email, "password": "password123", "full_name": name})
    return a


@pytest.fixture
def expert():
    return make_expert()


def cv_pdf(text_body: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text_body, fontsize=10)
    return doc.tobytes()


def drain():
    while run_db_once():
        pass


def decl(client: Api, attempt_id: str) -> list[str]:
    """Keys of every declaration this attempt requires (the expert ticks them all)."""
    return [d["key"] for d in client.ok("GET", f"/api/v1/me/attempts/{attempt_id}")["required_declarations"]]


def accept_invitation(client: Api, membership_id: str) -> dict:
    keys = [d["key"] for d in client.ok("GET", f"/api/v1/me/memberships/{membership_id}/declarations")]
    return client.ok("POST", f"/api/v1/me/invitations/{membership_id}/respond", json={"accept": True, "declarations": keys})


def assign_ops(email: str, project_ids=None, permissions=()) -> None:
    """Give an existing ops user explicit project assignments (default: every project that exists now) and delegated
    platform permissions, as an admin would on the Team access page."""
    from sqlalchemy import select

    from app.modules.access import service as access
    from app.modules.projects.models import Project

    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == email))
        actor = db.scalar(select(User).where(User.email == "ops@test.dev"))
        ids = project_ids if project_ids is not None else db.scalars(select(Project.id)).all()
        for pid in ids:
            if access.active_assignment(db, u.id, pid) is None:
                access.assign(db, u.id, pid, actor, note="test")
        held = set(db.scalars(select(OpsPermission.permission).where(OpsPermission.user_id == u.id,
                                                                     OpsPermission.revoked_at.is_(None))))
        for perm in set(permissions) - held:
            access.grant_permission(db, u.id, perm, actor)
        db.commit()


def admin_api() -> Api:
    """A signed-in admin (created on first use)."""
    from sqlalchemy import select

    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.email == "admin@test.dev")) is None:
            u = User(email="admin@test.dev", password_hash=hash_password("password123"), full_name="Ada Admin")
            u.roles += [UserRole(role="ops"), UserRole(role="admin")]
            db.add(u)
            db.commit()
    a = Api()
    a.ok("POST", "/api/v1/auth/login", json={"email": "admin@test.dev", "password": "password123"})
    return a
