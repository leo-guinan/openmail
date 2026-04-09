"""
OpenMail Bandit — Thompson Sampling Multi-Armed Bandit

Each variant has a Beta(alpha, beta) distribution.
- alpha = successes + 1 (prior)
- beta = failures + 1 (prior)

To select a variant: sample from each variant's Beta distribution,
pick the one with the highest sample.

After an outcome: update alpha (success) or beta (failure).

This converges fast because the signal is strong:
  demo_booked = strong success signal
  no_activity = weak failure signal
"""

import random
import sqlite3
from typing import Optional
from .db import get_db


def get_variant_for_email(email_id: int, outcome_type: str = "demo_request", db_path: str = None) -> Optional[int]:
    """
    Select the best variant for an email using Thompson sampling.

    Returns the variant_id with the highest sampled value from
    the Beta distribution. Falls back to first active variant if
    no bandit state exists yet.
    """
    conn = get_db(db_path)
    try:
        # Get all active variants for this email
        variants = conn.execute(
            "SELECT id FROM variants WHERE email_id = ? AND active = 1",
            (email_id,)
        ).fetchall()

        if not variants:
            return None

        best_variant = None
        best_sample = -1

        for v in variants:
            vid = v["id"]

            # Get bandit state for this variant + outcome type
            state = conn.execute(
                "SELECT alpha, beta FROM bandit_state WHERE variant_id = ? AND outcome_type = ?",
                (vid, outcome_type)
            ).fetchone()

            if state:
                alpha = state["alpha"]
                beta_val = state["beta"]
            else:
                # No data yet — use uniform prior
                alpha = 1.0
                beta_val = 1.0

            # Sample from Beta distribution
            sample = random.betavariate(alpha, beta_val)

            if sample > best_sample:
                best_sample = sample
                best_variant = vid

        return best_variant
    finally:
        conn.close()


def update_outcome(variant_id: int, outcome_type: str, success: bool, db_path: str = None):
    """
    Update bandit state after observing an outcome.

    success=True  → alpha += 1
    success=False → beta += 1
    """
    conn = get_db(db_path)
    try:
        # Check if state exists
        state = conn.execute(
            "SELECT id, alpha, beta, pulls, successes FROM bandit_state WHERE variant_id = ? AND outcome_type = ?",
            (variant_id, outcome_type)
        ).fetchone()

        if state:
            new_alpha = state["alpha"] + (1.0 if success else 0.0)
            new_beta = state["beta"] + (0.0 if success else 1.0)
            conn.execute("""
                UPDATE bandit_state
                SET alpha = ?, beta = ?, pulls = pulls + 1,
                    successes = successes + ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (new_alpha, new_beta, 1 if success else 0, state["id"]))
        else:
            conn.execute("""
                INSERT INTO bandit_state (variant_id, outcome_type, alpha, beta, pulls, successes)
                VALUES (?, ?, ?, ?, 1, ?)
            """, (variant_id, outcome_type,
                  1.0 + (1.0 if success else 0.0),
                  1.0 + (0.0 if success else 1.0),
                  1 if success else 0))

        conn.commit()
    finally:
        conn.close()


def get_variant_stats(email_id: int, outcome_type: str = "demo_request", db_path: str = None) -> list:
    """
    Get stats for all variants of an email.
    Returns list of dicts with variant info and bandit stats.
    """
    conn = get_db(db_path)
    try:
        rows = conn.execute("""
            SELECT
                v.id as variant_id,
                v.subject,
                v.active,
                COALESCE(bs.alpha, 1.0) as alpha,
                COALESCE(bs.beta, 1.0) as beta,
                COALESCE(bs.pulls, 0) as pulls,
                COALESCE(bs.successes, 0) as successes,
                CASE WHEN COALESCE(bs.pulls, 0) > 0
                    THEN CAST(COALESCE(bs.successes, 0) AS REAL) / bs.pulls
                    ELSE NULL
                END as observed_rate,
                COALESCE(bs.alpha, 1.0) / (COALESCE(bs.alpha, 1.0) + COALESCE(bs.beta, 1.0)) as expected_rate
            FROM variants v
            LEFT JOIN bandit_state bs ON bs.variant_id = v.id AND bs.outcome_type = ?
            WHERE v.email_id = ?
            ORDER BY expected_rate DESC
        """, (outcome_type, email_id)).fetchall()

        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_network_insights(outcome_type: str = "demo_request", min_pulls: int = 20, db_path: str = None) -> list:
    """
    Get insights across all variants — which patterns work best.
    Used for cross-city learning in the fork model.
    """
    conn = get_db(db_path)
    try:
        rows = conn.execute("""
            SELECT
                v.subject,
                v.body,
                bs.alpha,
                bs.beta,
                bs.pulls,
                bs.successes,
                bs.alpha / (bs.alpha + bs.beta) as expected_rate,
                e.position as sequence_position,
                s.name as sequence_name
            FROM bandit_state bs
            JOIN variants v ON v.id = bs.variant_id
            JOIN emails e ON e.id = v.email_id
            JOIN sequences s ON s.id = e.sequence_id
            WHERE bs.outcome_type = ?
              AND bs.pulls >= ?
            ORDER BY expected_rate DESC
            LIMIT 20
        """, (outcome_type, min_pulls)).fetchall()

        return [dict(r) for r in rows]
    finally:
        conn.close()
