import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import not_found
from app.core.security import current_user, require_expert
from app.modules.access import resolve
from app.modules.access.scope import Scope, load_scope, ops_scope
from app.modules.auth.models import User
from app.modules.experts import service as experts
from app.modules.integrity import service as integrity
from app.modules.proposals import service
from app.modules.proposals.models import Proposal, ProposalForm
from app.modules.proposals.schemas import DecideIn, DraftIn, FormIn, StartIn, SubmitIn

router = APIRouter(prefix="/api/v1", tags=["proposals"])


# --- Ops ---------------------------------------------------------------------------------------------------------------

def _form(db: Session, scope: Scope, form_id: uuid.UUID) -> ProposalForm:
    return resolve.by_project_column(db, scope, ProposalForm, form_id, "Proposal form")


@router.get("/ops/projects/{project_id}/proposal-forms")
def list_forms(project_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.project(db, scope, project_id)
    return [service.form_out(db, f) for f in service.forms_for_project(db, project_id)]


@router.post("/ops/projects/{project_id}/proposal-forms", status_code=201)
def create_form(project_id: uuid.UUID, body: FormIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.project(db, scope, project_id)
    f = service.create_form(db, project_id, body, scope.user)
    db.commit()
    return service.form_out(db, f)


@router.get("/ops/proposal-forms/{form_id}")
def get_form(form_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    f = _form(db, scope, form_id)
    return service.form_out(db, f)


@router.put("/ops/proposal-forms/{form_id}")
def update_form(form_id: uuid.UUID, body: FormIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _form(db, scope, form_id)
    user = scope.user
    f = service.update_form(db, form_id, body, user)
    db.commit()
    return service.form_out(db, f)


@router.post("/ops/proposal-forms/{form_id}/publish")
def publish_form(form_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _form(db, scope, form_id)
    user = scope.user
    f = service.publish_form(db, form_id, user)
    db.commit()
    return service.form_out(db, f)


@router.post("/ops/proposal-forms/{form_id}/versions", status_code=201)
def new_version(form_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _form(db, scope, form_id)
    user = scope.user
    f = service.new_version(db, form_id, user)
    db.commit()
    return service.form_out(db, f)


@router.post("/ops/proposal-forms/{form_id}/close")
def close_form(form_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    _form(db, scope, form_id)
    user = scope.user
    f = service.close_form(db, form_id, user)
    db.commit()
    return service.form_out(db, f)


@router.get("/ops/proposals")
def ops_proposals(status: str | None = None, form_id: uuid.UUID | None = None, scope: Scope = Depends(ops_scope),
                  db: Session = Depends(get_db)):
    return [service.proposal_out(db, p, ops=True)
            for p in service.ops_list(db, status, form_id, where=scope.where(Proposal.project_id))]


@router.get("/ops/proposals/{proposal_id}")
def ops_proposal(proposal_id: uuid.UUID, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    p = resolve.by_project_column(db, scope, Proposal, proposal_id, "Proposal")
    service.ensure_not_draft_for_ops(p)
    return service.proposal_out(db, p, ops=True) | {
        "form": service.form_out(db, p.form, ops=False),
        "integrity": {"detector": integrity.detector_status(),
                      "signals": [integrity.signal_out(s, True) for s in integrity.for_subject(db, "proposal", p.id)]}}


@router.post("/ops/proposals/{proposal_id}/decide")
def decide(proposal_id: uuid.UUID, body: DecideIn, scope: Scope = Depends(ops_scope), db: Session = Depends(get_db)):
    resolve.by_project_column(db, scope, Proposal, proposal_id, "Proposal")
    p = service.decide(db, proposal_id, body.outcome, body.reason, scope.user)
    db.commit()
    return service.proposal_out(db, p, ops=True)


# --- Expert ------------------------------------------------------------------------------------------------------------

@router.get("/me/proposal-forms")
def open_forms(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return service.open_forms(db, experts.profile_for_user(db, user))


@router.get("/me/proposals")
def my_proposals(user: User = Depends(require_expert), db: Session = Depends(get_db)):
    return [service.proposal_out(db, p) for p in service.mine(db, experts.profile_for_user(db, user))]


@router.post("/me/proposal-forms/{form_id}/proposals", status_code=201)
def start(form_id: uuid.UUID, body: StartIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = service.start(db, experts.profile_for_user(db, user), form_id, body.role, body.category, user)
    db.commit()
    return service.proposal_out(db, p)


@router.get("/me/proposals/{proposal_id}")
def my_proposal(proposal_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = service._own(db, experts.profile_for_user(db, user), proposal_id)
    return service.proposal_out(db, p) | {"form": service.form_out(db, p.form, ops=False),
                                         "required_declarations": [d.out() for d in service.required_declarations(db, p)]}


@router.put("/me/proposals/{proposal_id}/draft")
def save_draft(proposal_id: uuid.UUID, body: DraftIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = service.save_draft(db, experts.profile_for_user(db, user), proposal_id, body.answers)
    db.commit()
    return {"draft_saved_at": p.draft_saved_at.isoformat()}


@router.post("/me/proposals/{proposal_id}/submit")
def submit(proposal_id: uuid.UUID, body: SubmitIn, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = service.submit(db, experts.profile_for_user(db, user), proposal_id, body.answers, body.declarations, user)
    db.commit()
    return service.proposal_out(db, p)


@router.post("/me/proposals/{proposal_id}/files", status_code=201)
def upload_file(proposal_id: uuid.UUID, field_id: str = Form(...), file: UploadFile = File(...),
                user: User = Depends(require_expert), db: Session = Depends(get_db)):
    # Synchronous handler (runs in the threadpool): the DB transaction and storage upload never block the event loop.
    from app.core.config import get_settings
    from app.core.errors import DomainError

    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # never more than the limit plus one byte in memory
    if len(data) > limit:
        raise DomainError("file_too_large", f"Files must be under {get_settings().max_upload_mb} MB", 413)
    f = service.upload_file(db, experts.profile_for_user(db, user), proposal_id, field_id, file.filename or "file", data)
    db.commit()
    return service._file_out(f)


@router.get("/proposal-files/{file_id}/download")
def download_file(file_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The proposal's author, or ops for a selected file once the proposal has been submitted."""
    from app.integrations.storage import get_storage
    from app.modules.assessments.router import _send
    from app.modules.experts.models import ExpertProfile
    from app.modules.proposals.models import Proposal, ProposalFile

    f = db.get(ProposalFile, file_id)
    p = db.get(Proposal, f.proposal_id) if f else None
    if p is None:
        raise not_found("File")
    mine = db.scalar(select(ExpertProfile.id).where(ExpertProfile.user_id == user.id)) == p.expert_id
    # Ops see only files that were part of a submission (a proposal withdrawn after submitting keeps them) and that
    # the answers still select; replaced uploads stay private to the author.
    selected = service.is_selected(p, f)
    if not (mine or (user.has_role("ops", "admin") and p.submitted_at is not None and selected
                     and load_scope(db, user).can_access(p.project_id))):
        raise not_found("File")
    return _send(get_storage().get(f.storage_key), f.content_type, f.filename)


@router.post("/me/proposals/{proposal_id}/withdraw")
def withdraw(proposal_id: uuid.UUID, user: User = Depends(require_expert), db: Session = Depends(get_db)):
    p = service.withdraw(db, experts.profile_for_user(db, user), proposal_id, user)
    db.commit()
    return service.proposal_out(db, p)
