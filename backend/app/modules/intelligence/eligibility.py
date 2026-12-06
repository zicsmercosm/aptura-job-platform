"""Project eligibility: the hard requirements an expert must meet, shared by matching and final assignment.

Three outcomes, never collapsed into a boolean:
- eligible   : every requirement is verified against the expert's confirmed profile
- unknown    : nothing fails, but at least one requirement can't be verified (e.g. years of experience not recorded)
- ineligible : at least one requirement is verifiably not met

Assignment treats both `unknown` and `ineligible` as blockers. They are the only blockers an authorised user
(admin) may override, and only with a written reason that is stored on the membership and in the audit log."""
from dataclasses import dataclass, field
from typing import Literal

from app.core.errors import Blocker
from app.modules.experts.models import ExpertProfile
from app.modules.projects.models import Project

Status = Literal["eligible", "unknown", "ineligible"]

# Blocker codes produced here. Only these can be overridden at assignment.
OVERRIDABLE_CODES = frozenset({"missing_mandatory_skill", "insufficient_experience", "experience_unverified"})


def _norm(s: str) -> str:
    return s.strip().lower()


def skill_index(expert: ExpertProfile) -> dict:
    """Every name an expert's skills answer to (canonical name and catalogue aliases), mapped to the skill row.
    Project requirements are free text, so "js" must match an expert whose canonical skill is JavaScript."""
    index = {}
    for s in expert.skills:
        for name in [s.skill.name, *(s.skill.aliases or [])]:
            index.setdefault(_norm(name), s)
    return index


@dataclass
class Eligibility:
    status: Status
    blockers: list[Blocker] = field(default_factory=list)

    @property
    def eligible(self) -> bool:
        return self.status == "eligible"


def evaluate(project: Project, expert: ExpertProfile) -> Eligibility:
    blockers: list[Blocker] = []
    unknown = False
    have = skill_index(expert)
    missing = [s for s in project.mandatory_skills if _norm(s) not in have]
    if missing:
        blockers.append(Blocker("missing_mandatory_skill", f"Missing mandatory skill(s): {', '.join(missing)}", True))
    need = project.min_years_experience
    if need is not None and need > 0:
        if expert.years_experience is None:
            unknown = True
            blockers.append(Blocker("experience_unverified", f"Years of experience not recorded; project needs {need}+", True))
        elif expert.years_experience < need:
            blockers.append(Blocker("insufficient_experience", f"{expert.years_experience} years' experience, project needs {need}+", True))
    if any(b.code != "experience_unverified" for b in blockers):
        status: Status = "ineligible"
    elif unknown:
        status = "unknown"
    else:
        status = "eligible"
    return Eligibility(status, blockers)
