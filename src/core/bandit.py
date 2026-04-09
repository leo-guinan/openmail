"""
OpenMail Core: Thompson Sampling Bandit

The bandit decides which variant to use for each email.
It learns from business outcomes (not opens) and optimizes automatically.

This is backend-agnostic — works the same with Loops, SES, Kit, or any adapter.
"""

import random
import json
import sqlite3
from pathlib import Path
from typing import Optional
from datetime import datetime

DB_PATH = None  # Set by init()


def init(db_path: str = None):
    """Initialize the bandit database."""
    global DB_PATH
    DB_PATH = db_path or str(Path(__file__).parent.parent.parent / "openmail.db")

    conn = _db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS bandit_arms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            arm_key TEXT NOT NULL,
            outcome_type TEXT NOT NULL DEFAULT 'demo_request',
            alpha REAL DEFAULT 1.0,
            beta REAL DEFAULT 1.0,
            pulls INTEGER DEFAULT 0,
            successes INTEGER DEFAULT 0,
            metadata JSON DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(arm_key, outcome_type)
        );

        CREATE TABLE IF NOT EXISTS bandit_outcomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            arm_key TEXT NOT NULL,
            outcome_type TEXT NOT NULL,
            success BOOLEAN NOT NULL,
            context JSON DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_bandit_arms_key ON bandit_arms(arm_key);
        CREATE INDEX IF NOT EXISTS idx_bandit_outcomes_key ON bandit_outcomes(arm_key);
    """)
    conn.commit()
    conn.close()


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def select_arm(arm_keys: list[str], outcome_type: str = "demo_request") -> str:
    """
    Select the best arm using Thompson sampling.

    arm_keys: list of arm identifiers (e.g., variant IDs, send-time slots)
    outcome_type: what we're optimizing for

    Returns the arm_key with the highest sampled Beta value.
    """
    if not arm_keys:
        raise ValueError("No arms provided")

    conn = _db()
    try:
        best_key = None
        best_sample = -1

        for key in arm_keys:
            state = conn.execute(
                "SELECT alpha, beta FROM bandit_arms WHERE arm_key = ? AND outcome_type = ?",
                (key, outcome_type)
            ).fetchone()

            alpha = state["alpha"] if state else 1.0
            beta = state["beta"] if state else 1.0

            sample = random.betavariate(alpha, beta)

            if sample > best_sample:
                best_sample = sample
                best_key = key

        return best_key
    finally:
        conn.close()


def update(arm_key: str, outcome_type: str, success: bool, context: dict = None):
    """
    Update bandit state after observing an outcome.

    success=True  → alpha += 1
    success=False → beta += 1
    """
    conn = _db()
    try:
        state = conn.execute(
            "SELECT id, alpha, beta, pulls, successes FROM bandit_arms WHERE arm_key = ? AND outcome_type = ?",
            (arm_key, outcome_type)
        ).fetchone()

        if state:
            conn.execute("""
                UPDATE bandit_arms
                SET alpha = alpha + ?, beta = beta + ?,
                    pulls = pulls + 1, successes = successes + ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (1.0 if success else 0.0, 0.0 if success else 1.0, 1 if success else 0, state["id"]))
        else:
            conn.execute("""
                INSERT INTO bandit_arms (arm_key, outcome_type, alpha, beta, pulls, successes)
                VALUES (?, ?, ?, ?, 1, ?)
            """, (arm_key, outcome_type, 1.0 + (1.0 if success else 0.0), 1.0 + (0.0 if success else 1.0), 1 if success else 0))

        # Record the outcome
        conn.execute("""
            INSERT INTO bandit_outcomes (arm_key, outcome_type, success, context)
            VALUES (?, ?, ?, ?)
        """, (arm_key, outcome_type, success, json.dumps(context or {})))

        conn.commit()
    finally:
        conn.close()


def get_stats(arm_key: str, outcome_type: str = "demo_request") -> Optional[dict]:
    """Get stats for a single arm."""
    conn = _db()
    try:
        row = conn.execute(
            "SELECT * FROM bandit_arms WHERE arm_key = ? AND outcome_type = ?",
            (arm_key, outcome_type)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["expected_rate"] = d["alpha"] / (d["alpha"] + d["beta"])
        d["observed_rate"] = d["successes"] / d["pulls"] if d["pulls"] > 0 else None
        return d
    finally:
        conn.close()


def get_leaderboard(outcome_type: str = "demo_request", min_pulls: int = 5, limit: int = 20) -> list:
    """Get the top-performing arms."""
    conn = _db()
    try:
        rows = conn.execute("""
            SELECT arm_key, alpha, beta, pulls, successes,
                   alpha / (alpha + beta) as expected_rate,
                   CASE WHEN pulls > 0 THEN CAST(successes AS REAL) / pulls ELSE NULL END as observed_rate,
                   metadata, updated_at
            FROM bandit_arms
            WHERE outcome_type = ? AND pulls >= ?
            ORDER BY expected_rate DESC
            LIMIT ?
        """, (outcome_type, min_pulls, limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def export_state(outcome_type: str = "demo_request", min_pulls: int = 5) -> dict:
    """Export bandit state for sharing between cities."""
    conn = _db()
    try:
        rows = conn.execute("""
            SELECT arm_key, alpha, beta, pulls, successes, metadata
            FROM bandit_arms
            WHERE outcome_type = ? AND pulls >= ?
        """, (outcome_type, min_pulls)).fetchall()

        return {
            "outcome_type": outcome_type,
            "arms": [dict(r) for r in rows],
            "exported_at": datetime.now().isoformat(),
        }
    finally:
        conn.close()


def import_state(state: dict, weight: float = 0.2):
    """
    Import bandit state from another city.

    weight: how much to trust imported data vs local data (0-1).
    0.2 = imported data counts for 20% of the prior.
    """
    conn = _db()
    try:
        outcome_type = state["outcome_type"]
        for arm in state.get("arms", []):
            existing = conn.execute(
                "SELECT id, alpha, beta FROM bandit_arms WHERE arm_key = ? AND outcome_type = ?",
                (arm["arm_key"], outcome_type)
            ).fetchone()

            if existing:
                new_alpha = existing["alpha"] * (1 - weight) + arm["alpha"] * weight
                new_beta = existing["beta"] * (1 - weight) + arm["beta"] * weight
                conn.execute(
                    "UPDATE bandit_arms SET alpha = ?, beta = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (new_alpha, new_beta, existing["id"])
                )
            else:
                conn.execute("""
                    INSERT INTO bandit_arms (arm_key, outcome_type, alpha, beta, pulls, successes)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (arm["arm_key"], outcome_type,
                      arm["alpha"] * weight, arm["beta"] * weight,
                      int(arm["pulls"] * weight), int(arm["successes"] * weight)))

        conn.commit()
    finally:
        conn.close()
