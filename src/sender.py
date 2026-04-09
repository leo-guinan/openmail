"""
OpenMail Sender — AWS SES integration.

Handles:
- Sending individual emails via SES
- Bounce/complaint processing via SNS
- Deliverability tracking
"""

import os
import json
import re
from datetime import datetime
from typing import Optional

# SES client — lazy loaded so we can test without AWS credentials
_ses_client = None


def get_ses_client():
    global _ses_client
    if _ses_client is None:
        import boto3
        _ses_client = boto3.client(
            "ses",
            region_name=os.environ.get("AWS_REGION", "us-east-1"),
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
        )
    return _ses_client


def send_email(
    from_email: str,
    to_email: str,
    subject: str,
    body: str,
    reply_to: str = None,
    tags: dict = None,
    dry_run: bool = False,
) -> dict:
    """
    Send a single email via AWS SES.

    Returns dict with ses_message_id on success, or error info.
    """
    # Append unsubscribe link (CAN-SPAM compliance)
    unsubscribe_url = os.environ.get("OPENMAIL_UNSUBSCRIBE_URL", "https://aiforlancaster.com/unsubscribe")
    body_with_footer = f"{body}\n\n---\nTo unsubscribe: {unsubscribe_url}?email={to_email}"

    if dry_run:
        return {
            "success": True,
            "ses_message_id": f"dry-run-{datetime.now().timestamp()}",
            "dry_run": True,
        }

    try:
        client = get_ses_client()

        kwargs = {
            "Source": from_email,
            "Destination": {"ToAddresses": [to_email]},
            "Message": {
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {"Text": {"Data": body_with_footer, "Charset": "UTF-8"}},
            },
        }

        if reply_to:
            kwargs["ReplyToAddresses"] = [reply_to]

        # SES tags for analytics
        if tags:
            kwargs["Tags"] = [{"Name": k, "Value": str(v)} for k, v in tags.items()]

        response = client.send_email(**kwargs)

        return {
            "success": True,
            "ses_message_id": response["MessageId"],
        }

    except Exception as e:
        return {
            "success": False,
            "error": str(e),
        }


def process_bounce(notification: dict) -> dict:
    """
    Process an SNS bounce notification.

    Returns dict with bounce_type and affected_emails.
    """
    bounce = notification.get("bounce", {})
    bounce_type = bounce.get("bounceType", "unknown").lower()  # Permanent, Transient
    bounced_recipients = bounce.get("bouncedRecipients", [])

    emails = [r.get("emailAddress") for r in bounced_recipients if r.get("emailAddress")]

    return {
        "bounce_type": "hard" if bounce_type == "permanent" else "soft",
        "emails": emails,
        "timestamp": bounce.get("timestamp"),
    }


def process_complaint(notification: dict) -> list:
    """
    Process an SNS complaint notification.
    Returns list of email addresses that complained.
    """
    complaint = notification.get("complaint", {})
    recipients = complaint.get("complainedRecipients", [])
    return [r.get("emailAddress") for r in recipients if r.get("emailAddress")]


def validate_email(email: str) -> bool:
    """Basic email validation."""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(pattern, email))


def render_template(body: str, variables: dict) -> str:
    """
    Simple template rendering. Replaces {{variable}} with values.
    Supports: {{first_name}}, {{email}}, {{custom.field_name}}
    Falls back gracefully if variable not found.
    """
    def replacer(match):
        key = match.group(1).strip()
        # Handle default: {{name | default: "there"}}
        if "|" in key:
            parts = key.split("|", 1)
            key = parts[0].strip()
            default = parts[1].strip()
            if default.startswith("default:"):
                default = default[len("default:"):].strip().strip('"').strip("'")
            else:
                default = ""
        else:
            default = ""

        # Lookup
        value = variables.get(key, None)
        if value is None and "." in key:
            # Nested field: custom.business_name
            parts = key.split(".", 1)
            parent = variables.get(parts[0], {})
            if isinstance(parent, dict):
                value = parent.get(parts[1], None)

        return str(value) if value is not None else default

    return re.sub(r'\{\{(.+?)\}\}', replacer, body)
