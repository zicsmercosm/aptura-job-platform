"""AI-content detection boundary.

- Disabled by default. Unavailable or disabled means "not checked": never a pass, never a fail.
- The fixture provider returns deterministic, clearly labelled simulated results for demos and tests.
- A detector result is one review signal for a person. It never changes a score, a status or a matching rank, and it
  is never combined into an aggregate "cheating score".
- Haiku (or any general LLM) is not used as an authorship classifier.

Extension point: a real provider such as Pangram would implement `AIContentDetector.check` behind this interface,
send only the answer text (no identity), and be enabled per environment after a shadow-mode evaluation (results logged
for reviewers to compare, not shown as findings) and a validated contract. Not implemented in this build."""
import hashlib
from dataclasses import dataclass
from typing import Protocol

from app.core.config import get_settings


@dataclass(frozen=True)
class DetectorResult:
    provider: str
    status: str  # not_checked | checked
    score: float | None = None  # provider's own likelihood that text is AI-generated, 0..1
    simulated: bool = False
    note: str = ""


class AIContentDetector(Protocol):
    name: str

    def check(self, text: str) -> DetectorResult: ...


class DisabledDetector:
    name = "disabled"

    def check(self, text: str) -> DetectorResult:
        return DetectorResult(self.name, "not_checked", note="AI-content detection is disabled")


class FixtureDetector:
    """Simulated: a hash of the text, not an analysis of it."""

    name = "fixture"
    MIN_WORDS = 50

    def check(self, text: str) -> DetectorResult:
        if len(text.split()) < self.MIN_WORDS:
            return DetectorResult(self.name, "not_checked", simulated=True, note=f"Fewer than {self.MIN_WORDS} words")
        h = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
        return DetectorResult(self.name, "checked", score=round((h % 1000) / 1000, 3), simulated=True,
                              note="Simulated fixture result, not a real detector")


def get_detector() -> AIContentDetector:
    return FixtureDetector() if get_settings().ai_content_detector == "fixture" else DisabledDetector()
