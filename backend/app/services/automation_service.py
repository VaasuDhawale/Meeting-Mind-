"""
Tells n8n about finished meetings.

n8n is optional. The event is sent after the analysis has been answered, so a problem with n8n
cannot fail or delay it and only shows in the automation status of the meeting.
"""

import asyncio
from datetime import UTC
from typing import Any

import httpx
import structlog
from sqlalchemy import update

from app.config import settings
from app.db.models import MeetingSession
from app.db.session import async_session_factory

logger = structlog.get_logger()

MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 1

HINTS = {
    401: " Check N8N_WEBHOOK_SECRET.",
    403: " Check N8N_WEBHOOK_SECRET.",
    404: " Check N8N_WEBHOOK_URL and that the workflow is published.",
}


def build_event(session: MeetingSession) -> dict[str, Any]:
    """Only what the email needs: no transcript, no quotes from it and no file paths."""
    return {
        "event": "meeting.completed",
        "session_id": session.id,
        # Uploads are always stored as "source.<ext>". Only the demo keeps its file name.
        "is_demo": (session.file_path or "").endswith("faculty_demo_meeting.mp4"),
        "title": session.title,
        # The database stores UTC but does not say so
        "created_at": session.created_at.replace(tzinfo=UTC).isoformat(),
        "duration_seconds": session.duration_seconds,
        "ai_provider": session.ai_provider,
        "summary": session.summary,
        "decisions": [
            item.get("decision") if isinstance(item, dict) else item
            for item in session.decisions or []
        ],
        "action_items": [
            {
                "task": item.get("task"),
                "owner": item.get("owner") or item.get("assignee"),
                "deadline": item.get("deadline") or item.get("due_date"),
            }
            for item in session.action_items or []
        ],
    }


async def _post_event(event: dict[str, Any]) -> str | None:
    """Return None if n8n received the event, otherwise what went wrong."""
    error = None
    # Creating a client loads certificates, which would stop the whole API for up to a second
    new_client = await asyncio.to_thread(httpx.AsyncClient, timeout=settings.n8n_timeout_seconds)
    async with new_client as client:
        for attempt in range(MAX_ATTEMPTS):
            await asyncio.sleep(attempt * RETRY_DELAY_SECONDS)
            try:
                response = await client.post(
                    settings.n8n_webhook_url,
                    json=event,
                    headers={"X-MeetingMind-Secret": settings.n8n_webhook_secret},
                )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                error = "Could not connect to n8n. Is it running?"
                continue
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                # Trying again could send the reviewer a second email
                return "n8n did not answer, but it may have received the event."
            except (httpx.InvalidURL, httpx.UnsupportedProtocol):
                return "N8N_WEBHOOK_URL is not a valid http:// or https:// address."

            if response.is_success:
                return None
            error = f"n8n answered with HTTP {response.status_code}."
            if response.status_code < 500:
                return error + HINTS.get(response.status_code, "")
    return error


async def send_meeting_completed(session_id: str) -> str | None:
    """Send the event and store the result. Return what went wrong, or None if it was received."""
    async with async_session_factory() as db:
        session = await db.get(MeetingSession, session_id)
    if session is None:
        return "The meeting has been deleted."

    try:
        error = await _post_event(build_event(session))
    except Exception as exc:
        # Never the text of the exception: "Illegal header value ..." would show the secret
        error = f"Unexpected error while sending ({type(exc).__name__})."

    if error:
        logger.warning("Could not send meeting to n8n", session_id=session_id, error=error)
    else:
        logger.info("Sent meeting to n8n", session_id=session_id)
    async with async_session_factory() as db:
        await db.execute(
            update(MeetingSession)
            .where(MeetingSession.id == session_id)
            .values(automation_status="failed" if error else "sent", automation_error=error)
        )
        await db.commit()
    return error


async def fail_interrupted_sends() -> None:
    """A send that was running when the server stopped would otherwise stay "pending" forever."""
    async with async_session_factory() as db:
        await db.execute(
            update(MeetingSession)
            .where(MeetingSession.automation_status == "pending")
            .values(
                automation_status="failed",
                automation_error="The server stopped while sending the event to n8n.",
            )
        )
        await db.commit()
