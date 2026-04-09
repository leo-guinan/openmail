"""
OpenMail Fork — Multi-city support for the aiforlancaster model.

Each city gets its own OpenMail instance. This module handles:
- Seeding from a template (the Lancaster welcome sequence)
- Localizing content (swap city names, local references)
- Exporting/importing learning data (bandit insights, not subscriber data)
"""

import json
import re
from .db import get_db, init_db
from .seed import EMAILS as LANCASTER_EMAILS


def localize_sequence(city_name: str, state: str = "Ohio", db_path: str = None):
    """
    Create a localized version of the Lancaster welcome sequence.

    Replaces "Lancaster" references with the target city.
    Creates the full sequence with emails and variants.
    """
    init_db(db_path)
    conn = get_db(db_path)

    sequence_name = f"AI for {city_name} Welcome"

    # Check if exists
    existing = conn.execute("SELECT id FROM sequences WHERE name = ?", (sequence_name,)).fetchone()
    if existing:
        print(f"Sequence '{sequence_name}' already exists. Skipping.")
        conn.close()
        return existing["id"]

    # Create sequence
    cur = conn.execute("INSERT INTO sequences (name, description) VALUES (?, ?)",
                       (sequence_name, f"7-email welcome sequence for {city_name} PDF downloaders"))
    sequence_id = cur.lastrowid

    # Localize and create emails
    for email_data in LANCASTER_EMAILS:
        subject = _localize(email_data["subject"], city_name, state)
        body = _localize(email_data["body"], city_name, state)

        cur = conn.execute(
            "INSERT INTO emails (sequence_id, position, send_delay_days) VALUES (?, ?, ?)",
            (sequence_id, email_data["position"], email_data["send_delay_days"])
        )
        email_id = cur.lastrowid

        cur = conn.execute(
            "INSERT INTO variants (email_id, subject, body) VALUES (?, ?, ?)",
            (email_id, subject, body)
        )
        variant_id = cur.lastrowid

        for outcome_type in ["demo_request", "click", "open"]:
            conn.execute(
                "INSERT INTO bandit_state (variant_id, outcome_type) VALUES (?, ?)",
                (variant_id, outcome_type)
            )

    # Create forms
    conn.execute("""
        INSERT INTO forms (name, sequence_id, fields, redirect_url)
        VALUES (?, ?, ?, ?)
    """, (f"{city_name} PDF Download", sequence_id,
          json.dumps(["first_name", "email_address", "source"]),
          "/?book=sent"))

    conn.commit()
    conn.close()
    print(f"Localized sequence for {city_name}: {sequence_id}")
    return sequence_id


def _localize(text: str, city_name: str, state: str) -> str:
    """Replace Lancaster references with the target city."""
    text = re.sub(r'Lancaster', city_name, text)
    text = re.sub(r'Fairfield County', f'{city_name} area', text)
    text = re.sub(r'Main Street', 'Main Street', text)  # Keep generic
    text = re.sub(r'aiforlancaster\.com', f'ai-for-{city_name.lower().replace(" ", "-")}.com', text)
    return text


def export_insights(outcome_type: str = "demo_request", min_pulls: int = 10, db_path: str = None) -> dict:
    """
    Export learning insights for sharing between cities.

    Returns patterns that worked — not subscriber data.
    Safe to share publicly.
    """
    conn = get_db(db_path)
    try:
        rows = conn.execute("""
            SELECT
                v.subject,
                LENGTH(v.body) as body_length,
                bs.alpha,
                bs.beta,
                bs.pulls,
                bs.successes,
                ROUND(bs.alpha / (bs.alpha + bs.beta), 3) as expected_rate,
                e.position as sequence_position,
                e.send_delay_days,
                s.name as sequence_name
            FROM bandit_state bs
            JOIN variants v ON v.id = bs.variant_id
            JOIN emails e ON e.id = v.email_id
            JOIN sequences s ON s.id = e.sequence_id
            WHERE bs.outcome_type = ?
              AND bs.pulls >= ?
            ORDER BY expected_rate DESC
        """, (outcome_type, min_pulls)).fetchall()

        return {
            "outcome_type": outcome_type,
            "insights": [dict(r) for r in rows],
            "exported_at": __import__("datetime").datetime.now().isoformat(),
        }
    finally:
        conn.close()


def import_insights(insights: dict, db_path: str = None):
    """
    Import learning insights from another city.

    Adjusts bandit priors based on shared patterns.
    Does NOT copy subscriber data.
    """
    conn = get_db(db_path)
    try:
        outcome_type = insights["outcome_type"]

        for insight in insights.get("insights", []):
            # Find matching variants by subject line
            variants = conn.execute(
                "SELECT id FROM variants WHERE subject = ?",
                (insight["subject"],)
            ).fetchall()

            for v in variants:
                # Check if bandit state exists
                state = conn.execute(
                    "SELECT id FROM bandit_state WHERE variant_id = ? AND outcome_type = ?",
                    (v["id"], outcome_type)
                ).fetchone()

                if state:
                    # Adjust prior based on imported data
                    # Weight imported data at 20% (we trust local data more)
                    import_weight = 0.2
                    local_weight = 0.8

                    existing = conn.execute(
                        "SELECT alpha, beta FROM bandit_state WHERE id = ?",
                        (state["id"],)
                    ).fetchone()

                    new_alpha = existing["alpha"] * local_weight + insight["alpha"] * import_weight
                    new_beta = existing["beta"] * local_weight + insight["beta"] * import_weight

                    conn.execute(
                        "UPDATE bandit_state SET alpha = ?, beta = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (new_alpha, new_beta, state["id"])
                    )

        conn.commit()
        print(f"Imported {len(insights.get('insights', []))} insights for {outcome_type}")
    finally:
        conn.close()
