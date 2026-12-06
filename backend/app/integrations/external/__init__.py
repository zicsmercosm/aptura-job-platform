"""Boundaries to Aptura's external recruiting and onboarding systems. No live integration exists in this build: there
are no credentials, permissions or validated contracts, so every provider here is disabled and says so.

- Recruiting (Ashby): candidates and applications live in Ashby today. `RecruitingSyncProvider` is the adapter a future
  one-way sync would implement (import candidate + application stage; push decision status back). Until then the
  platform is the system of record only for what it creates, and nothing claims to be synced.
- Onboarding and contracting (Deel): contracts, compliance documents, KYC and payments happen in Deel. The local
  identity check (a person views an uploaded document) and the typed-name MSA signature in `onboarding` are trial
  stand-ins and are labelled "local, not Deel" in the UI. `OnboardingProvider` is the adapter a Deel integration would
  implement (create contract, read contract and KYC status). Payments are never executed here.
- Task platform: see app/modules/earnings/provider.py (mock only, every value labelled simulated).
"""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SyncStatus:
    provider: str
    enabled: bool
    note: str


class RecruitingSyncProvider(Protocol):
    name: str

    def status(self) -> SyncStatus: ...

    def push_application_status(self, application_id: str, status: str) -> None: ...


class OnboardingProvider(Protocol):
    name: str

    def status(self) -> SyncStatus: ...

    def contract_status(self, expert_id: str) -> str | None: ...


class DisabledAshby:
    name = "ashby"

    def status(self) -> SyncStatus:
        return SyncStatus(self.name, False, "Not connected: no credentials or validated contract. Nothing is synced.")

    def push_application_status(self, application_id: str, status: str) -> None:
        return None  # deliberately a no-op; callers must not report a sync


class DisabledDeel:
    name = "deel"

    def status(self) -> SyncStatus:
        return SyncStatus(self.name, False, "Not connected. Local identity review and typed-name MSA signing are trial "
                                            "stand-ins, not Deel.")

    def contract_status(self, expert_id: str) -> str | None:
        return None  # unknown, never "signed"


def integration_status() -> list[dict]:
    from app.modules.earnings.provider import get_provider

    out = [vars(DisabledAshby().status()), vars(DisabledDeel().status())]
    out.append({"provider": get_provider().name, "enabled": True, "note": "Mock task platform: every value is simulated."})
    return out
