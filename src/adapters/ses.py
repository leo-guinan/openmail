"""
OpenMail Adapter: AWS SES

For users who want full control over email sending.
Requires more setup but no per-email cost beyond SES rates ($0.10/1K).
Does NOT handle sequences, A/B, or templates — that's the intelligence layer.
"""

import os
import json
import re
from typing import Optional
from .base import EmailAdapter

# Lazy-loaded SES client
_ses_client = None


def _get_ses():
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


class SESAdapter(EmailAdapter):
    """
    AWS SES adapter.

    Minimal adapter — SES handles sending only.
    Sequences, contacts, and A/B are managed by OpenMail's intelligence layer.
    """

    def __init__(self, from_email: str = None, reply_to: str = None):
        self.from_email = from_email or os.environ.get("OPENMAIL_FROM_EMAIL", "hello@example.com")
        self.reply_to = reply_to or os.environ.get("OPENMAIL_REPLY_TO", self.from_email)
        # In-memory contact store (replace with DB in production)
        self._contacts = {}

    def get_name(self) -> str:
        return "ses"

    def get_capabilities(self) -> dict:
        return {
            "sequences": False,       # OpenMail handles this
            "transactional": True,    # SES sends the email
            "events": False,          # No event system in SES
            "ab_testing": False,      # OpenMail handles this
            "webhooks": True,         # SNS for bounces/complaints
            "contacts": False,        # OpenMail manages contacts
            "mailing_lists": False,
        }

    async def create_contact(self, email: str, first_name: str = None, properties: dict = None) -> dict:
        """Store contact locally (SES doesn't have contacts)."""
        contact = {"email": email, "first_name": first_name or "", **(properties or {})}
        self._contacts[email] = contact
        return {"success": True, "id": email, **contact}

    async def update_contact(self, email: str, properties: dict) -> dict:
        """Update local contact."""
        if email in self._contacts:
            self._contacts[email].update(properties)
            return {"success": True}
        return {"success": False, "error": "Contact not found"}

    async def find_contact(self, email: str) -> Optional[dict]:
        return self._contacts.get(email)

    async def delete_contact(self, email: str) -> bool:
        return self._contacts.pop(email, None) is not None

    async def send_event(self, email: str, event_name: str, properties: dict = None) -> dict:
        """SES has no event system. Use send_transactional instead."""
        return {"success": False, "error": "SES does not support events. Use send_transactional."}

    async def send_transactional(self, email: str, template_id: str, data_variables: dict = None) -> dict:
        """
        Send an email via SES.

        template_id is treated as the email body (plain text).
        data_variables are rendered into the body.
        """
        body = template_id  # For SES, template_id IS the body
        if data_variables:
            body = self._render(template_id, data_variables)

        subject = data_variables.get("subject", "Message from OpenMail") if data_variables else "Message from OpenMail"

        try:
            client = _get_ses()
            response = client.send_email(
                Source=self.from_email,
                Destination={"ToAddresses": [email]},
                Message={
                    "Subject": {"Data": subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": body, "Charset": "UTF-8"}},
                },
                ReplyToAddresses=[self.reply_to],
            )
            return {"success": True, "ses_message_id": response["MessageId"]}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def list_contacts(self, limit: int = 50, offset: int = 0, filters: dict = None) -> list:
        contacts = list(self._contacts.values())
        return contacts[offset:offset + limit]

    def _render(self, template: str, variables: dict) -> str:
        """Simple {{variable}} template rendering."""
        def replacer(match):
            key = match.group(1).strip()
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
            value = variables.get(key, None)
            if value is None and "." in key:
                parent_key, child_key = key.split(".", 1)
                parent = variables.get(parent_key, {})
                if isinstance(parent, dict):
                    value = parent.get(child_key, None)
            return str(value) if value is not None else default
        return re.sub(r'\{\{(.+?)\}\}', replacer, template)
