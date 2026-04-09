"""
OpenMail Core: Outcome Tracking

Tracks the signal chain:
  email_sent → opened → clicked → demo_page → demo_request → purchase

Each signal is stronger than the last.
The bandit optimizes for the strongest available signal.
"""

import json
import sqlite3
from pathlib import Path
from datetime import datetime

DB_PATH = None  # Set by init()

# Signal hierarchy — stronger signals have higher weight
SIGNAL_WEIGHTS = {
    "email_sent": 0.0,
    "opened": 0.1,
    "clicked": 0.3,
    "demo_page": 0.5,
    "demo_request": 0.8,
    "demo_completed": 0.9,
    "purchase": 1.0,
}


def init(db_path: str = None):
    global DB_PATH
    DB_PATH = db_path or str(Path(__file__).parent.parent.parent / "openmail.db")

    conn = _db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS outcomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contact_email TEXT NOT NULL,
            outcome_type TEXT NOT NULL,
            outcome_value REAL DEFAULT 1.0,
            arm_key TEXT,
            source TEXT DEFAULT 'api',
            metadata JSON DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS contacts (
            email TEXT PRIMARY KEY,
            first_name TEXT,
            properties JSON DEFAULT '{}',
            engagement_score REAL DEFAULT 0.0,
            preferred_send_hour INTEGER DEFAULT 9,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_outcomes_email ON outcomes(contact_email);
        CREATE INDEX IF NOT EXISTS idx_outcomes_type ON outcomes(outcome_type);
        CREATE INDEX IF NOT EXISTS idx_outcomes_arm ON outcomes(arm_key);
    """)
    conn.commit()
    conn.close()


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def record(
    contact_email: str,
    outcome_type: str,
    arm_key: str = None,
    metadata: dict = None,
    source: str = "api",
):
    """
    Record an outcome signal.

    Also updates the bandit if an arm_key is provided
    and the signal is strong enough.
    """
    from . import bandit

    weight = SIGNAL_WEIGHTS.get(outcome_type, 0.5)

    conn = _db()
    try:
        # Record outcome
        conn.execute("""
            INSERT INTO outcomes (contact_email, outcome_type, outcome_value, arm_key, source, metadata)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (contact_email, outcome_type, weight, arm_key, source, json.dumps(metadata or {})))

        # Update contact engagement score
        conn.execute("""
            UPDATE contacts
            SET engagement_score = engagement_score + ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE email = ?
        """, (weight, contact_email))

        conn.commit()
    finally:
        conn.close()

    # Update bandit if we have an arm key and signal is meaningful
    if arm_key and weight >= 0.3:
        is_success = outcome_type in ("demo_request", "demo_completed", "purchase")
        bandit.update(arm_key, outcome_type, is_success, metadata)


def get_stats(outcome_type: str = None, days: int = 30) -> dict:
    """Get outcome statistics."""
    conn = _db()
    try:
        if outcome_type:
            total = conn.execute(
                "SELECT COUNT(*) as c FROM outcomes WHERE outcome_type = ?",
                (outcome_type,)
            ).fetchone()["c"]
        else:
            total = conn.execute("SELECT COUNT(*) as c FROM outcomes").fetchone()["c"]

        by_type = conn.execute("""
            SELECT outcome_type, COUNT(*) as count, AVG(outcome_value) as avg_value
            FROM outcomes
            GROUP BY outcome_type
            ORDER BY avg_value DESC
        """).fetchall()

        return {
            "total": total,
            "by_type": [dict(r) for r in by_type],
        }
    finally:
        conn.close()


def get_contact_journey(email: str) -> list:
    """Get the full outcome journey for a contact."""
    conn = _db()
    try:
        rows = conn.execute("""
            SELECT outcome_type, outcome_value, arm_key, metadata, created_at
            FROM outcomes WHERE contact_email = ?
            ORDER BY created_at
        """, (email,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def upsert_contact(email: str, first_name: str = None, properties: dict = None):
    """Create or update a contact."""
    conn = _db()
    try:
        conn.execute("""
            INSERT INTO contacts (email, first_name, properties)
            VALUES (?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                first_name = COALESCE(excluded.first_name, contacts.first_name),
                properties = json_patch(COALESCE(contacts.properties, '{}'), excluded.properties),
                updated_at = CURRENT_TIMESTAMP
        """, (email, first_name, json.dumps(properties or {})))
        conn.commit()
    finally:
        conn.close()


def get_contact(email: str) -> dict:
    """Get a contact."""
    conn = _db()
    try:
        row = conn.execute("SELECT * FROM contacts WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()
