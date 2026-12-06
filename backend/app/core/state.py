"""Small explicit state machines. Each aggregate declares its allowed transitions."""
from app.core.errors import DomainError


class StateMachine:
    def __init__(self, name: str, transitions: dict[str, set[str]]):
        self.name = name
        self.transitions = transitions

    def can(self, current: str, target: str) -> bool:
        return target in self.transitions.get(current, set())

    def assert_can(self, current: str, target: str) -> None:
        if not self.can(current, target):
            raise DomainError(
                "invalid_transition",
                f"{self.name} cannot move from '{current}' to '{target}'",
                409,
            )


JOB = StateMachine("Job", {"draft": {"published"}, "published": {"closed"}, "closed": {"published"}})

APPLICATION = StateMachine(
    "Application",
    {
        "submitted": {"assessing", "under_review", "withdrawn", "rejected"},
        "assessing": {"under_review", "rejected", "withdrawn"},
        "under_review": {"accepted", "rejected", "assessing", "withdrawn"},
        "rejected": {"under_review", "assessing"},  # audited reopening by ops; assessing after an extra attempt
        "accepted": set(),
        "withdrawn": set(),
    },
)

ATTEMPT = StateMachine(
    "Assessment attempt",
    {
        "in_progress": {"submitted"},
        "submitted": {"grading", "auto_graded", "awaiting_review"},
        "grading": {"auto_graded", "awaiting_review", "grading_failed"},
        "grading_failed": {"grading", "awaiting_review"},
        "auto_graded": {"passed", "failed"},
        "awaiting_review": {"passed", "failed"},
        "passed": {"failed"},  # ops override with reason
        "failed": {"passed"},
    },
)

OFFER = StateMachine(
    "Offer", {"sent": {"accepted", "declined", "withdrawn", "expired"}}
)

IDENTITY = StateMachine("Identity verification", {"pending": {"verified", "rejected"}})

MEMBERSHIP = StateMachine(
    "Project membership",
    {
        "invited": {"requirements_pending", "ready", "declined", "expired", "withdrawn"},
        "requirements_pending": {"ready", "declined", "removed"},
        "ready": {"assigned", "requirements_pending", "declined", "removed"},
        "assigned": {"completed", "removed"},
        "completed": set(),
        "removed": set(),
        "declined": set(),
    },
)

PROPOSAL = StateMachine(
    "Proposal",
    {
        "draft": {"submitted", "withdrawn"},
        "submitted": {"accepted", "rejected", "withdrawn"},
        "accepted": set(),
        "rejected": set(),
        "withdrawn": set(),
    },
)

SIGNAL = StateMachine(
    "Integrity signal",
    {
        "open": {"shared", "dismissed"},
        "shared": {"responded", "dismissed", "confirmed_violation"},
        "responded": {"dismissed", "confirmed_violation"},
        "dismissed": set(),
        "confirmed_violation": {"dismissed"},  # a person can reverse it on appeal, with a reason
    },
)
