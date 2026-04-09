"""
OpenMail API — Agent-native REST interface.

Every operation the agent needs:
- Create/manage subscribers
- Create/manage sequences and emails
- Create/manage forms
- Enroll subscribers in sequences
- Record outcomes
- Get analytics and bandit stats
- Run the queue worker
"""

import json
import os
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, EmailStr

from .db import init_db, get_db
from .bandit import get_variant_for_email, update_outcome, get_variant_stats, get_network_insights
from .queue import process_due_emails
from .sender import validate_email, render_template

app = FastAPI(title="OpenMail", version="0.1.0")

# Initialize database on startup
@app.on_event("startup")
async def startup():
    init_db()


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class SubscriberCreate(BaseModel):
    email: str
    first_name: Optional[str] = None
    fields: Optional[dict] = {}
    tags: Optional[list] = []

class SequenceCreate(BaseModel):
    name: str
    description: Optional[str] = None

class EmailCreate(BaseModel):
    position: int
    send_delay_days: int = 0

class VariantCreate(BaseModel):
    subject: str
    body: str
    weight: float = 1.0

class EnrollRequest(BaseModel):
    subscriber_id: int
    sequence_id: int

class OutcomeRecord(BaseModel):
    subscriber_id: int
    send_id: Optional[int] = None
    outcome_type: str  # open, click, demo_page, demo_request, demo_completed, purchase
    outcome_value: float = 1.0
    metadata: Optional[dict] = {}

class FormCreate(BaseModel):
    name: str
    sequence_id: Optional[int] = None
    fields: Optional[list] = []
    redirect_url: Optional[str] = None


# ---------------------------------------------------------------------------
# Subscribers
# ---------------------------------------------------------------------------

@app.post("/api/subscribers")
async def create_subscriber(data: SubscriberCreate):
    """Create or update a subscriber."""
    if not validate_email(data.email):
        raise HTTPException(400, "Invalid email address")

    conn = get_db()
    try:
        # Upsert
        conn.execute("""
            INSERT INTO subscribers (email, first_name, fields, tags)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                first_name = COALESCE(excluded.first_name, subscribers.first_name),
                fields = json_patch(COALESCE(subscribers.fields, '{}'), excluded.fields),
                updated_at = CURRENT_TIMESTAMP
        """, (data.email, data.first_name, json.dumps(data.fields), json.dumps(data.tags)))
        conn.commit()

        sub = conn.execute("SELECT * FROM subscribers WHERE email = ?", (data.email,)).fetchone()
        return dict(sub)
    finally:
        conn.close()


@app.get("/api/subscribers")
async def list_subscribers(tag: str = None, limit: int = 50):
    """List subscribers, optionally filtered by tag."""
    conn = get_db()
    try:
        if tag:
            rows = conn.execute(
                "SELECT * FROM subscribers WHERE tags LIKE ? ORDER BY created_at DESC LIMIT ?",
                (f'%"{tag}"%', limit)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM subscribers ORDER BY created_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
        return {"subscribers": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/subscribers/{subscriber_id}")
async def get_subscriber(subscriber_id: int):
    """Get a subscriber by ID."""
    conn = get_db()
    try:
        sub = conn.execute("SELECT * FROM subscribers WHERE id = ?", (subscriber_id,)).fetchone()
        if not sub:
            raise HTTPException(404, "Subscriber not found")
        return dict(sub)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Sequences
# ---------------------------------------------------------------------------

@app.post("/api/sequences")
async def create_sequence(data: SequenceCreate):
    """Create a new email sequence."""
    conn = get_db()
    try:
        cur = conn.execute("INSERT INTO sequences (name, description) VALUES (?, ?)", (data.name, data.description))
        conn.commit()
        seq = conn.execute("SELECT * FROM sequences WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(seq)
    finally:
        conn.close()


@app.get("/api/sequences")
async def list_sequences():
    """List all sequences."""
    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM sequences ORDER BY created_at DESC").fetchall()
        result = []
        for seq in rows:
            d = dict(seq)
            email_count = conn.execute("SELECT COUNT(*) as c FROM emails WHERE sequence_id = ?", (seq["id"],)).fetchone()["c"]
            enrollment_count = conn.execute("SELECT COUNT(*) as c FROM enrollments WHERE sequence_id = ?", (seq["id"],)).fetchone()["c"]
            d["email_count"] = email_count
            d["enrollment_count"] = enrollment_count
            result.append(d)
        return {"sequences": result}
    finally:
        conn.close()


@app.get("/api/sequences/{sequence_id}")
async def get_sequence(sequence_id: int):
    """Get sequence with its emails and variants."""
    conn = get_db()
    try:
        seq = conn.execute("SELECT * FROM sequences WHERE id = ?", (sequence_id,)).fetchone()
        if not seq:
            raise HTTPException(404, "Sequence not found")

        emails = conn.execute(
            "SELECT * FROM emails WHERE sequence_id = ? ORDER BY position",
            (sequence_id,)
        ).fetchall()

        result = dict(seq)
        result["emails"] = []
        for email in emails:
            ed = dict(email)
            variants = conn.execute("SELECT * FROM variants WHERE email_id = ?", (email["id"],)).fetchall()
            ed["variants"] = [dict(v) for v in variants]
            result["emails"].append(ed)

        return result
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Emails & Variants
# ---------------------------------------------------------------------------

@app.post("/api/sequences/{sequence_id}/emails")
async def create_email(sequence_id: int, data: EmailCreate):
    """Add an email position to a sequence."""
    conn = get_db()
    try:
        # Verify sequence exists
        seq = conn.execute("SELECT id FROM sequences WHERE id = ?", (sequence_id,)).fetchone()
        if not seq:
            raise HTTPException(404, "Sequence not found")

        cur = conn.execute(
            "INSERT INTO emails (sequence_id, position, send_delay_days) VALUES (?, ?, ?)",
            (sequence_id, data.position, data.send_delay_days)
        )
        conn.commit()
        email = conn.execute("SELECT * FROM emails WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(email)
    finally:
        conn.close()


@app.post("/api/emails/{email_id}/variants")
async def create_variant(email_id: int, data: VariantCreate):
    """Add a variant (subject + body) to an email position."""
    conn = get_db()
    try:
        email = conn.execute("SELECT id FROM emails WHERE id = ?", (email_id,)).fetchone()
        if not email:
            raise HTTPException(404, "Email not found")

        cur = conn.execute(
            "INSERT INTO variants (email_id, subject, body, weight) VALUES (?, ?, ?, ?)",
            (email_id, data.subject, data.body, data.weight)
        )
        conn.commit()

        # Initialize bandit state for this variant
        for outcome_type in ["demo_request", "click", "open"]:
            conn.execute(
                "INSERT INTO bandit_state (variant_id, outcome_type) VALUES (?, ?)",
                (cur.lastrowid, outcome_type)
            )
        conn.commit()

        variant = conn.execute("SELECT * FROM variants WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(variant)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Enrollments
# ---------------------------------------------------------------------------

@app.post("/api/enroll")
async def enroll_subscriber(data: EnrollRequest):
    """Enroll a subscriber in a sequence."""
    conn = get_db()
    try:
        # Check subscriber exists
        sub = conn.execute("SELECT id FROM subscribers WHERE id = ?", (data.subscriber_id,)).fetchone()
        if not sub:
            raise HTTPException(404, "Subscriber not found")

        # Check sequence exists
        seq = conn.execute("SELECT id FROM sequences WHERE id = ?", (data.sequence_id,)).fetchone()
        if not seq:
            raise HTTPException(404, "Sequence not found")

        # Upsert enrollment
        conn.execute("""
            INSERT INTO enrollments (subscriber_id, sequence_id)
            VALUES (?, ?)
            ON CONFLICT(subscriber_id, sequence_id) DO UPDATE SET
                status = 'active',
                current_position = 0,
                enrolled_at = CURRENT_TIMESTAMP
        """, (data.subscriber_id, data.sequence_id))
        conn.commit()

        enrollment = conn.execute(
            "SELECT * FROM enrollments WHERE subscriber_id = ? AND sequence_id = ?",
            (data.subscriber_id, data.sequence_id)
        ).fetchone()
        return dict(enrollment)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Forms
# ---------------------------------------------------------------------------

@app.post("/api/forms")
async def create_form(data: FormCreate):
    """Create a form endpoint that auto-enrolls subscribers."""
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO forms (name, sequence_id, fields, redirect_url) VALUES (?, ?, ?, ?)",
            (data.name, data.sequence_id, json.dumps(data.fields), data.redirect_url)
        )
        conn.commit()
        form = conn.execute("SELECT * FROM forms WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(form)
    finally:
        conn.close()


@app.get("/api/forms")
async def list_forms():
    """List all forms."""
    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM forms ORDER BY created_at DESC").fetchall()
        return {"forms": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.post("/forms/{form_id}/submit")
async def submit_form(form_id: int, request: Request):
    """
    Handle form submission. Creates subscriber, enrolls in sequence, redirects.

    This is the endpoint that HTML forms POST to.
    """
    conn = get_db()
    try:
        form = conn.execute("SELECT * FROM forms WHERE id = ? AND active = 1", (form_id,)).fetchone()
        if not form:
            raise HTTPException(404, "Form not found")

        # Parse form data
        body = await request.form()
        form_data = dict(body)

        email = form_data.get("email_address", "").strip()
        if not email or not validate_email(email):
            raise HTTPException(400, "Valid email required")

        first_name = form_data.get("first_name", form_data.get("name", "")).strip() or None

        # Extract custom fields
        custom_fields = {}
        for key, value in form_data.items():
            if key.startswith("fields[") and key.endswith("]"):
                field_name = key[7:-1]
                custom_fields[field_name] = value
            elif key not in ("email_address", "first_name", "name"):
                custom_fields[key] = value

        # Create/update subscriber
        conn.execute("""
            INSERT INTO subscribers (email, first_name, fields)
            VALUES (?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                first_name = COALESCE(excluded.first_name, subscribers.first_name),
                fields = json_patch(COALESCE(subscribers.fields, '{}'), excluded.fields),
                updated_at = CURRENT_TIMESTAMP
        """, (email, first_name, json.dumps(custom_fields)))
        conn.commit()

        sub = conn.execute("SELECT id FROM subscribers WHERE email = ?", (email,)).fetchone()

        # Auto-enroll in sequence if form has one
        if form["sequence_id"]:
            conn.execute("""
                INSERT INTO enrollments (subscriber_id, sequence_id)
                VALUES (?, ?)
                ON CONFLICT(subscriber_id, sequence_id) DO UPDATE SET
                    status = 'active',
                    current_position = 0,
                    enrolled_at = CURRENT_TIMESTAMP
            """, (sub["id"], form["sequence_id"]))
            conn.commit()

        # Redirect
        redirect_url = form["redirect_url"] or "/"
        return RedirectResponse(url=redirect_url, status_code=302)

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------

@app.post("/api/outcomes")
async def record_outcome(data: OutcomeRecord):
    """Record an outcome signal."""
    conn = get_db()
    try:
        conn.execute("""
            INSERT INTO outcomes (subscriber_id, send_id, outcome_type, outcome_value, metadata)
            VALUES (?, ?, ?, ?, ?)
        """, (data.subscriber_id, data.send_id, data.outcome_type, data.outcome_value, json.dumps(data.metadata)))

        # Update bandit if we have a send_id
        if data.send_id:
            send = conn.execute("SELECT variant_id FROM sends WHERE id = ?", (data.send_id,)).fetchone()
            if send:
                is_success = data.outcome_type in ("demo_request", "demo_completed", "purchase")
                update_outcome(send["variant_id"], data.outcome_type, is_success)

        # Update subscriber engagement score
        conn.execute("""
            UPDATE subscribers
            SET engagement_score = engagement_score + ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (data.outcome_value, data.subscriber_id))

        conn.commit()
        return {"status": "recorded"}
    finally:
        conn.close()


@app.get("/api/outcomes/stats")
async def outcome_stats(outcome_type: str = "demo_request", email_id: int = None):
    """Get outcome statistics, optionally per email."""
    conn = get_db()
    try:
        if email_id:
            stats = get_variant_stats(email_id, outcome_type)
            return {"email_id": email_id, "outcome_type": outcome_type, "variants": stats}
        else:
            # Global stats
            total = conn.execute(
                "SELECT COUNT(*) as c FROM outcomes WHERE outcome_type = ?",
                (outcome_type,)
            ).fetchone()["c"]
            by_day = conn.execute("""
                SELECT DATE(created_at) as day, COUNT(*) as count
                FROM outcomes WHERE outcome_type = ?
                GROUP BY DATE(created_at) ORDER BY day DESC LIMIT 30
            """, (outcome_type,)).fetchall()
            return {
                "outcome_type": outcome_type,
                "total": total,
                "by_day": [dict(r) for r in by_day],
            }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------

@app.get("/api/analytics/overview")
async def analytics_overview():
    """High-level analytics."""
    conn = get_db()
    try:
        subscribers = conn.execute("SELECT COUNT(*) as c FROM subscribers").fetchone()["c"]
        sequences = conn.execute("SELECT COUNT(*) as c FROM sequences").fetchone()["c"]
        sends = conn.execute("SELECT COUNT(*) as c FROM sends").fetchone()["c"]
        opens = conn.execute("SELECT COUNT(*) as c FROM sends WHERE opened_at IS NOT NULL").fetchone()["c"]
        clicks = conn.execute("SELECT COUNT(*) as c FROM sends WHERE clicked_at IS NOT NULL").fetchone()["c"]
        outcomes = conn.execute("SELECT COUNT(*) as c FROM outcomes").fetchone()["c"]
        demo_requests = conn.execute(
            "SELECT COUNT(*) as c FROM outcomes WHERE outcome_type = 'demo_request'"
        ).fetchone()["c"]

        return {
            "subscribers": subscribers,
            "sequences": sequences,
            "total_sends": sends,
            "opens": opens,
            "clicks": clicks,
            "total_outcomes": outcomes,
            "demo_requests": demo_requests,
            "open_rate": round(opens / sends * 100, 1) if sends else 0,
            "click_rate": round(clicks / sends * 100, 1) if sends else 0,
        }
    finally:
        conn.close()


@app.get("/api/analytics/sequence/{sequence_id}")
async def analytics_sequence(sequence_id: int):
    """Analytics for a specific sequence."""
    conn = get_db()
    try:
        enrollments = conn.execute(
            "SELECT COUNT(*) as c FROM enrollments WHERE sequence_id = ?",
            (sequence_id,)
        ).fetchone()["c"]
        completed = conn.execute(
            "SELECT COUNT(*) as c FROM enrollments WHERE sequence_id = ? AND status = 'completed'",
            (sequence_id,)
        ).fetchone()["c"]
        sends = conn.execute("""
            SELECT COUNT(*) as c FROM sends s
            JOIN enrollments e ON e.id = s.enrollment_id
            WHERE e.sequence_id = ?
        """, (sequence_id,)).fetchone()["c"]

        # Per-position stats
        positions = conn.execute("""
            SELECT
                s.email_position,
                COUNT(*) as sent,
                SUM(CASE WHEN s.opened_at IS NOT NULL THEN 1 ELSE 0 END) as opens,
                SUM(CASE WHEN s.clicked_at IS NOT NULL THEN 1 ELSE 0 END) as clicks
            FROM sends s
            JOIN enrollments e ON e.id = s.enrollment_id
            WHERE e.sequence_id = ?
            GROUP BY s.email_position
            ORDER BY s.email_position
        """, (sequence_id,)).fetchall()

        return {
            "sequence_id": sequence_id,
            "enrollments": enrollments,
            "completed": completed,
            "completion_rate": round(completed / enrollments * 100, 1) if enrollments else 0,
            "total_sends": sends,
            "positions": [dict(p) for p in positions],
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

@app.post("/api/worker/run")
async def run_worker_once():
    """Run the queue worker once. For cron or manual triggers."""
    stats = process_due_emails()
    return stats


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8900)))
