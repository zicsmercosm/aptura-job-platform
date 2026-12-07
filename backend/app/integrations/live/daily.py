"""Daily REST client for live interviews: private rooms and short-lived, room-scoped meeting tokens.

Only the API and the live agent use it. The Daily API key never leaves the server; the browser receives one meeting
token for one room, without owner or admin rights, that expires (and ejects the holder) at the interview deadline.
Recording, chat, screen share and dial-out stay off. Errors never include the key or the response body."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

_ROOM_NAME = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class DailyError(RuntimeError):
    """A Daily API failure. The message holds only the operation and the HTTP status."""


@dataclass(frozen=True)
class DailyRoom:
    name: str
    url: str
    expires_at: int  # unix seconds


class DailyClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None, transport: httpx.BaseTransport | None = None):
        s = get_settings()
        key = api_key or (s.daily_api_key.get_secret_value() if s.daily_api_key else None)
        if not key:
            raise DailyError("DAILY_API_KEY is not configured")
        url = base_url or s.daily_api_url
        if not str(url).startswith("https://"):
            raise DailyError("DAILY_API_URL must use https (the API key is sent with every request)")
        self._client = httpx.Client(
            base_url=url, timeout=httpx.Timeout(15.0, connect=5.0), transport=transport,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "DailyClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _call(self, op: str, method: str, path: str, json: dict | None = None, ok_statuses: tuple[int, ...] = ()) -> dict:
        try:
            r = self._client.request(method, path, json=json)
        except httpx.HTTPError as exc:
            raise DailyError(f"Daily {op} failed ({type(exc).__name__})") from None
        if r.status_code in ok_statuses:
            return {}
        if not 200 <= r.status_code < 300:  # redirects included: a change that didn't happen is never reported as done
            raise DailyError(f"Daily {op} failed (HTTP {r.status_code})")
        if not r.content:
            return {}
        try:
            data = r.json()
        except ValueError:
            raise DailyError(f"Daily {op} returned an unexpected response") from None
        if not isinstance(data, dict):
            raise DailyError(f"Daily {op} returned an unexpected response")
        return data

    def create_room(self, name: str, expires_at: int) -> DailyRoom:
        """A private room that ends the meeting at `expires_at` (eject_at_room_exp) and holds two participants: the
        candidate and the AI interviewer. Recording is never enabled."""
        if not _ROOM_NAME.match(name):
            raise DailyError("Invalid room name")
        body = {
            "name": name,
            "privacy": "private",
            "properties": {
                "exp": int(expires_at),
                "eject_at_room_exp": True,
                "max_participants": 2,
                "enable_chat": False,
                "enable_screenshare": False,
                "enable_knocking": False,
                "enable_prejoin_ui": False,
                "enable_transcription_storage": False,
                "enable_dialout": False,
                "start_video_off": False,
            },
        }
        data = self._call("create room", "POST", "/rooms", body)
        url, room_name = data.get("url"), data.get("name")
        if not isinstance(url, str) or not url.startswith("https://") or room_name != name:
            raise DailyError("Daily create room returned an unexpected response")
        return DailyRoom(name=name, url=url, expires_at=int(expires_at))

    def set_room_expiry(self, name: str, expires_at: int) -> None:
        """Move the room's expiry (and so its ejection) after an audited deadline extension."""
        if not _ROOM_NAME.match(name):
            raise DailyError("Invalid room name")
        self._call("update room", "POST", f"/rooms/{name}", {"properties": {"exp": int(expires_at), "eject_at_room_exp": True}})

    def create_token(self, room_name: str, *, user_id: str, user_name: str, expires_at: int,
                     not_before: int | None = None, eject_at_expiry: bool = True) -> str:
        """A meeting token for exactly one room, never an owner, without admin permissions. With eject_at_expiry the
        holder is removed at `expires_at`; otherwise `expires_at` only ends joining and the room's expiry ejects."""
        if not _ROOM_NAME.match(room_name):
            raise DailyError("Invalid room name")
        props = {
            "room_name": room_name,
            "exp": int(expires_at),
            "eject_at_token_exp": eject_at_expiry,
            "is_owner": False,
            "user_id": user_id[:36],
            "user_name": user_name[:60],
            "enable_screenshare": False,
            "start_cloud_recording": False,
            # Audio only: the camera preview stays in the candidate's browser and the interviewer has no video.
            "permissions": {"canAdmin": False, "canSend": ["audio"]},
        }
        if not_before is not None:
            props["nbf"] = int(not_before)
        data = self._call("create token", "POST", "/meeting-tokens", {"properties": props})
        token = data.get("token")
        if not isinstance(token, str) or not token:
            raise DailyError("Daily create token returned an unexpected response")
        return token

    def delete_room(self, name: str) -> None:
        """Idempotent: a room that is already gone (404) counts as deleted."""
        if not _ROOM_NAME.match(name):
            raise DailyError("Invalid room name")
        self._call("delete room", "DELETE", f"/rooms/{name}", ok_statuses=(404,))

    def eject_users(self, name: str, user_ids: list[str]) -> None:
        """Remove the named users (the meeting-token `user_id`s) from a room now. Idempotent: a missing room is fine."""
        if not _ROOM_NAME.match(name):
            raise DailyError("Invalid room name")
        if user_ids:
            self._call("eject", "POST", f"/rooms/{name}/eject", {"user_ids": [u[:36] for u in user_ids[:100]]},
                       ok_statuses=(404,))


def now() -> int:
    return int(time.time())
