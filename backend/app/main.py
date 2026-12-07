"""FastAPI application: one API serving the expert portal and the back-office."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import app.core.models_registry  # noqa: F401
from app.core.errors import register_error_handlers
from app.modules import dashboard
from app.modules.applications.router import router as applications
from app.modules.assessments.router import router as assessments
from app.modules.auth.router import router as auth
from app.modules.compliance.router import router as compliance
from app.modules.experts.router import router as experts
from app.modules.intelligence.router import router as talent
from app.modules.jobs.router import router as jobs
from app.modules.notifications.router import router as notifications
from app.modules.onboarding.router import router as onboarding
from app.modules.projects.router import router as projects
from app.modules.workforce.router import router as workforce
from app.modules.sourcing.router import router as sourcing
from app.modules.hub.router import router as hub
from app.modules.assistant.router import router as assistant
from app.modules import expert_dashboard
from app.modules.earnings.router import router as earnings
from app.modules.interviews.router import router as interviews
from app.modules.proposals.router import router as proposals
from app.modules.integrity.router import router as integrity
from app.modules.workspaces import router as workspaces
from app.modules.access.router import router as access

app = FastAPI(title="Expert Sourcing Platform API", version="0.1.0")
register_error_handlers(app)

for r in (interviews, earnings, workforce, sourcing, hub, assistant, expert_dashboard.router, auth, jobs, applications, experts, assessments, onboarding, projects, talent, notifications, dashboard.router,
          compliance, proposals, integrity, workspaces, access):
    app.include_router(r)


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    """Mutations must carry a custom header. Browsers can't add it cross-site without a CORS preflight,
    which this API never grants, so a forged form post from another origin is rejected."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/"):
        if request.headers.get("x-requested-with") != "fetch":
            return JSONResponse({"error": {"code": "csrf", "message": "Missing X-Requested-With header", "blocked_by": []}}, 403)
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(p) for p in first.get("loc", []) if p not in ("body", "query"))
    msg = first.get("msg", "Invalid input").removeprefix("Value error, ")
    # Only location, message and type: "ctx" can hold the exception object (not JSON) and "input" echoes what was sent.
    details = [{"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "validation_error", "message": f"{loc}: {msg}" if loc else msg, "blocked_by": [], "details": details}},
        headers={},
    )


@app.get("/api/health")
def health():
    return {"status": "ok"}
