"""
OpenMail API — Agent-native interface for email optimization.

The API works the same regardless of which email backend is plugged in.
The adapter handles the backend-specific stuff.
The intelligence layer handles optimization.

Usage:
    LOOPS_API_KEY=xxx python -m src.api
    OPENMAIL_BACKEND=loops python -m src.api
    OPENMAIL_BACKEND=ses AWS_ACCESS_KEY_ID=xxx python -m src.api
"""

import os
import json
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from .core import bandit, outcomes
from .adapters.base import EmailAdapter
from .adapters.loops import LoopsAdapter
from .adapters.ses import SESAdapter

app = FastAPI(
    title="OpenMail",
    version="0.2.0",
    description="Agent-native email platform with self-optimizing learning loops",
)

# ---------------------------------------------------------------------------
# Adapter selection
# ---------------------------------------------------------------------------

def get_adapter() -> EmailAdapter:
    """Get the configured email adapter."""
    backend = os.environ.get("OPENMAIL_BACKEND", "loops").lower()

    if backend == "loops":
        return LoopsAdapter()
    elif backend == "ses":
        return SESAdapter()
    else:
        raise ValueError(f"Unknown backend: {backend}. Use 'loops' or 'ses'.")


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

@app.on_event("startup")
async def startup():
    db_path = os.environ.get("OPENMAIL_DB")
    bandit.init(db_path)
    outcomes.init(db_path)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class ContactCreate(BaseModel):
    email: str
    first_name: Optional[str] = None
    properties: Optional[dict] = {}

class ContactUpdate(BaseModel):
    properties: dict

class EventSend(BaseModel):
    email: str
    event_name: str
    properties: Optional[dict] = {}

class TransactionalSend(BaseModel):
    email: str
    template_id: str
    data_variables: Optional[dict] = {}

class OutcomeRecord(BaseModel):
    contact_email: str
    outcome_type: str  # opened, clicked, demo_page, demo_request, demo_completed, purchase
    arm_key: Optional[str] = None
    metadata: Optional[dict] = {}

class BanditSelect(BaseModel):
    arm_keys: list[str]
    outcome_type: Optional[str] = "demo_request"


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------

@app.post("/api/contacts")
async def create_contact(data: ContactCreate):
    """Create a contact in the email backend + local store."""
    adapter = get_adapter()

    # Create in backend
    result = await adapter.create_contact(data.email, data.first_name, data.properties)

    # Store locally for outcome tracking
    outcomes.upsert_contact(data.email, data.first_name, data.properties)

    return result


@app.patch("/api/contacts/{email}")
async def update_contact(email: str, data: ContactUpdate):
    """Update a contact's properties."""
    adapter = get_adapter()
    result = await adapter.update_contact(email, data.properties)
    outcomes.upsert_contact(email, properties=data.properties)
    return result


@app.get("/api/contacts/{email}")
async def get_contact(email: str):
    """Get a contact with local + backend data."""
    adapter = get_adapter()
    backend_contact = await adapter.find_contact(email)
    local_contact = outcomes.get_contact(email)
    return {"backend": backend_contact, "local": local_contact}


@app.get("/api/contacts")
async def list_contacts(limit: int = 50, offset: int = 0):
    """List contacts."""
    adapter = get_adapter()
    contacts = await adapter.list_contacts(limit=limit, offset=offset)
    return {"contacts": contacts, "adapter": adapter.get_name()}


# ---------------------------------------------------------------------------
# Events (sequence triggers)
# ---------------------------------------------------------------------------

@app.post("/api/events")
async def send_event(data: EventSend):
    """
    Send an event to trigger a sequence.

    In Loops, this triggers a "Loop" (automated sequence).
    In SES, this returns an error (use transactional instead).

    The bandit can be used to select which event variant to send.
    """
    adapter = get_adapter()

    if not adapter.get_capabilities().get("events"):
        raise HTTPException(400, f"Adapter '{adapter.get_name()}' does not support events. Use /api/transactional.")

    # Enrich event with local contact data
    local = outcomes.get_contact(data.email)
    enriched_properties = {**(local or {}).get("properties", {}), **(data.properties or {})}

    result = await adapter.send_event(data.email, data.event_name, enriched_properties)

    # Record that we sent something
    outcomes.record(data.email, "email_sent", metadata={"event_name": data.event_name})

    return result


# ---------------------------------------------------------------------------
# Transactional emails
# ---------------------------------------------------------------------------

@app.post("/api/transactional")
async def send_transactional(data: TransactionalSend):
    """Send a transactional email."""
    adapter = get_adapter()
    result = await adapter.send_transactional(data.email, data.template_id, data.data_variables)

    if result.get("success"):
        outcomes.record(data.email, "email_sent", metadata={"template_id": data.template_id})

    return result


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------

@app.post("/api/outcomes")
async def record_outcome(data: OutcomeRecord):
    """
    Record an outcome signal.

    This is the core of the learning loop.
    Each outcome updates the bandit and the contact's engagement score.
    """
    outcomes.record(
        contact_email=data.contact_email,
        outcome_type=data.outcome_type,
        arm_key=data.arm_key,
        metadata=data.metadata,
    )
    return {"status": "recorded", "outcome_type": data.outcome_type}


@app.get("/api/outcomes/stats")
async def outcome_stats(outcome_type: str = None):
    """Get outcome statistics."""
    return outcomes.get_stats(outcome_type)


@app.get("/api/outcomes/{email}")
async def contact_outcomes(email: str):
    """Get the full outcome journey for a contact."""
    return {"email": email, "journey": outcomes.get_contact_journey(email)}


# ---------------------------------------------------------------------------
# Bandit
# ---------------------------------------------------------------------------

@app.post("/api/bandit/select")
async def bandit_select(data: BanditSelect):
    """
    Select the best arm using Thompson sampling.

    Use this to pick which variant to send:
      bandit_select({"arm_keys": ["subject_a", "subject_b"], "outcome_type": "demo_request"})
      → returns {"arm_key": "subject_b"}  (whichever has highest sampled value)
    """
    selected = bandit.select_arm(data.arm_keys, data.outcome_type)
    stats = bandit.get_stats(selected, data.outcome_type)
    return {"selected": selected, "stats": stats}


@app.get("/api/bandit/leaderboard")
async def bandit_leaderboard(outcome_type: str = "demo_request", min_pulls: int = 5):
    """Get the top-performing arms."""
    return {"arms": bandit.get_leaderboard(outcome_type, min_pulls)}


@app.post("/api/bandit/export")
async def bandit_export(outcome_type: str = "demo_request"):
    """Export bandit state for sharing between cities."""
    return bandit.export_state(outcome_type)


@app.post("/api/bandit/import")
async def bandit_import(state: dict, weight: float = 0.2):
    """Import bandit state from another city."""
    bandit.import_state(state, weight)
    return {"status": "imported", "arms": len(state.get("arms", []))}


# ---------------------------------------------------------------------------
# Webhooks (for receiving outcomes from email backend)
# ---------------------------------------------------------------------------

@app.post("/webhooks/loops")
async def webhook_loops(request: Request):
    """
    Receive webhook events from Loops.

    Loops can send webhooks for: email sent, opened, clicked, etc.
    We translate these into outcome signals.
    """
    body = await request.json()
    event_type = body.get("type", "")

    # Map Loops event types to our outcome types
    outcome_map = {
        "email.sent": "email_sent",
        "email.delivered": "email_sent",  # Treat delivered same as sent
        "email.opened": "opened",
        "email.clicked": "clicked",
        "email.complained": None,  # Skip complaints
        "email.hard_bounced": None,  # Skip bounces
    }

    outcome_type = outcome_map.get(event_type)
    if not outcome_type:
        return {"status": "ignored", "event_type": event_type}

    email = body.get("email", body.get("recipient", ""))
    if not email:
        return {"status": "no_email"}

    outcomes.record(
        contact_email=email,
        outcome_type=outcome_type,
        metadata={"source": "loops_webhook", "event_type": event_type},
    )

    return {"status": "recorded"}


@app.post("/webhooks/demo")
async def webhook_demo(request: Request):
    """
    Receive webhook from demo page form submissions.

    Wire this up to the aiforlancaster.com/demo form or any
    form that indicates a demo request.
    """
    body = await request.json()
    email = body.get("email", body.get("email_address", ""))
    business_type = body.get("business_type", body.get("fields", {}).get("business_type", ""))

    if not email:
        return {"status": "no_email"}

    outcomes.record(
        contact_email=email,
        outcome_type="demo_request",
        metadata={"source": "demo_webhook", "business_type": business_type},
    )

    return {"status": "recorded"}


@app.post("/webhooks/incoming")
async def webhook_incoming(request: Request):
    """
    Unified webhook endpoint. Auto-detects the source and routes.

    Handles:
    - Loops events (has "type" field like "email.opened")
    - Demo form submissions (has "business_type" or "pain_point")
    - Generic outcomes (has "outcome_type")
    - Custom events (has "event_name")

    Wire everything to: https://openmail.metaspn.network/webhooks/incoming
    """
    body = await request.json()

    # Detect source by payload structure

    # Loops webhook: has "type" field like "email.opened"
    if "type" in body and body["type"].startswith("email."):
        event_type = body["type"]
        outcome_map = {
            "email.sent": "email_sent",
            "email.delivered": "email_sent",
            "email.opened": "opened",
            "email.clicked": "clicked",
        }
        outcome_type = outcome_map.get(event_type)
        if not outcome_type:
            return {"status": "ignored", "source": "loops", "event_type": event_type}

        email = body.get("email", body.get("recipient", ""))
        if not email:
            return {"status": "no_email"}

        outcomes.record(
            contact_email=email,
            outcome_type=outcome_type,
            metadata={"source": "loops", "event_type": event_type},
        )
        return {"status": "recorded", "source": "loops"}

    # Explicit outcome: has "outcome_type"
    if "outcome_type" in body:
        email = body.get("contact_email", body.get("email", ""))
        if not email:
            return {"status": "no_email"}

        outcomes.record(
            contact_email=email,
            outcome_type=body["outcome_type"],
            arm_key=body.get("arm_key"),
            metadata={"source": "explicit", **body.get("metadata", {})},
        )
        return {"status": "recorded", "source": "explicit"}

    # Demo form submission: has "business_type" or "pain_point"
    if "business_type" in body or "pain_point" in body or "businessName" in body:
        email = body.get("email", body.get("email_address", ""))
        if not email:
            return {"status": "no_email"}

        outcomes.record(
            contact_email=email,
            outcome_type="demo_request",
            metadata={"source": "demo_form", **body},
        )
        return {"status": "recorded", "source": "demo_form"}

    # Fallback: try to extract email and record as generic outcome
    email = body.get("email", body.get("email_address", body.get("contact_email", "")))
    if email:
        outcomes.record(
            contact_email=email,
            outcome_type="email_sent",
            metadata={"source": "unknown", "payload": body},
        )
        return {"status": "recorded", "source": "unknown"}

    return {"status": "unrecognized", "hint": "Could not detect webhook source from payload"}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health():
    adapter = get_adapter()
    return {
        "status": "ok",
        "version": "0.2.0",
        "backend": adapter.get_name(),
        "capabilities": adapter.get_capabilities(),
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8900))
    print(f"OpenMail starting on port {port}")
    print(f"Backend: {os.environ.get('OPENMAIL_BACKEND', 'loops')}")
    uvicorn.run(app, host="0.0.0.0", port=port)
