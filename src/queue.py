"""
OpenMail Queue — Email scheduling and delivery.

The queue checks for emails that need to be sent:
1. Find active enrollments where the next email is due
2. Select the best variant via Thompson sampling
3. Render the template with subscriber data
4. Send via SES
5. Record the send
6. Advance the enrollment position
"""

import json
import os
from datetime import datetime, timedelta
from typing import Optional

from .db import get_db
from .bandit import get_variant_for_email
from .sender import send_email, render_template, validate_email

FROM_EMAIL = os.environ.get("OPENMAIL_FROM_EMAIL", "Leo@aiforlancaster.com")
REPLY_TO = os.environ.get("OPENMAIL_REPLY_TO", "Leo@aiforlancaster.com")
OUTCOME_TYPE = os.environ.get("OPENMAIL_OUTCOME_TYPE", "demo_request")
DRY_RUN = os.environ.get("OPENMAIL_DRY_RUN", "false").lower() == "true"


def get_due_emails(db_path: str = None) -> list:
    """
    Find all emails that should be sent now.

    Logic:
    - Enrollment is active
    - Subscriber hasn't received the next email in the sequence
    - The send delay has elapsed since enrollment (or since last send)
    """
    conn = get_db(db_path)
    try:
        rows = conn.execute("""
            SELECT
                e.id as enrollment_id,
                e.subscriber_id,
                e.sequence_id,
                e.current_position,
                e.enrolled_at,
                sub.email,
                sub.first_name,
                sub.fields,
                sub.best_send_hour,
                next_email.id as email_id,
                next_email.send_delay_days,
                next_email.position as next_position
            FROM enrollments e
            JOIN subscribers sub ON sub.id = e.subscriber_id
            JOIN emails next_email ON next_email.sequence_id = e.sequence_id
                AND next_email.position = e.current_position
            WHERE e.status = 'active'
              AND NOT EXISTS (
                  SELECT 1 FROM sends s
                  WHERE s.enrollment_id = e.id
                  AND s.email_position = next_email.position
              )
              AND datetime(e.enrolled_at, '+' || next_email.send_delay_days || ' days') <= datetime('now')
            ORDER BY e.enrolled_at
        """).fetchall()

        return [dict(r) for r in rows]
    finally:
        conn.close()


def process_due_emails(db_path: str = None) -> dict:
    """
    Process all emails that are due to be sent.

    Returns stats about what was sent.
    """
    due = get_due_emails(db_path)
    stats = {"checked": len(due), "sent": 0, "failed": 0, "skipped": 0}

    for item in due:
        result = send_due_email(item, db_path)
        if result == "sent":
            stats["sent"] += 1
        elif result == "failed":
            stats["failed"] += 1
        else:
            stats["skipped"] += 1

    return stats


def send_due_email(item: dict, db_path: str = None) -> str:
    """
    Send a single due email.

    Returns: "sent", "failed", or "skipped"
    """
    conn = get_db(db_path)

    try:
        # Check send hour preference
        now_hour = datetime.now().hour
        preferred_hour = item.get("best_send_hour", 9)

        # If we're more than 3 hours off from preferred, defer
        # (but don't defer if it's been more than 24h past due)
        # This is a simple heuristic — the bandit will optimize send times later

        # Get the best variant via Thompson sampling
        variant_id = get_variant_for_email(item["email_id"], OUTCOME_TYPE, db_path)
        if not variant_id:
            return "skipped"

        # Get variant content
        variant = conn.execute(
            "SELECT subject, body FROM variants WHERE id = ?",
            (variant_id,)
        ).fetchone()

        if not variant:
            return "skipped"

        # Render template
        fields = json.loads(item["fields"]) if isinstance(item["fields"], str) else (item["fields"] or {})
        variables = {
            "first_name": item["first_name"] or "",
            "email": item["email"],
            **fields,
        }

        subject = render_template(variant["subject"], variables)
        body = render_template(variant["body"], variables)

        # Send
        result = send_email(
            from_email=FROM_EMAIL,
            to_email=item["email"],
            subject=subject,
            body=body,
            reply_to=REPLY_TO,
            tags={
                "sequence_id": item["sequence_id"],
                "email_position": item["next_position"],
                "variant_id": variant_id,
            },
            dry_run=DRY_RUN,
        )

        if result["success"]:
            # Record the send
            conn.execute("""
                INSERT INTO sends (enrollment_id, variant_id, email_position, ses_message_id)
                VALUES (?, ?, ?, ?)
            """, (item["enrollment_id"], variant_id, item["next_position"], result.get("ses_message_id")))

            # Advance enrollment position
            conn.execute("""
                UPDATE enrollments
                SET current_position = current_position + 1,
                    status = CASE
                        WHEN current_position + 1 >= (
                            SELECT COUNT(*) FROM emails WHERE sequence_id = ?
                        ) THEN 'completed'
                        ELSE 'active'
                    END
                WHERE id = ?
            """, (item["sequence_id"], item["enrollment_id"]))

            conn.commit()
            return "sent"
        else:
            conn.execute("""
                INSERT INTO sends (enrollment_id, variant_id, email_position, bounced_at, bounce_type)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP, 'hard')
            """, (item["enrollment_id"], variant_id, item["next_position"]))
            conn.commit()
            return "failed"

    finally:
        conn.close()


def run_worker(interval_seconds: int = 60, max_iterations: int = None):
    """
    Run the queue worker loop.

    Checks for due emails every interval_seconds.
    Set max_iterations for testing, None for infinite.
    """
    import time

    iteration = 0
    print(f"OpenMail worker started. Checking every {interval_seconds}s.")

    while max_iterations is None or iteration < max_iterations:
        stats = process_due_emails()

        if stats["sent"] > 0 or stats["failed"] > 0:
            print(f"[{datetime.now().isoformat()}] Sent: {stats['sent']}, Failed: {stats['failed']}, Skipped: {stats['skipped']}")

        iteration += 1
        if max_iterations and iteration >= max_iterations:
            break

        time.sleep(interval_seconds)

    print("Worker stopped.")


if __name__ == "__main__":
    run_worker(max_iterations=1)
