"""
OpenMail Adapter: Loops.so

Loops handles: sending, templates, sequences, A/B, deliverability, bounces.
We handle: contact enrichment, events, outcome tracking, bandit optimization.
"""

import os
import httpx
from typing import Optional
from .base import EmailAdapter


class LoopsAdapter(EmailAdapter):
    """Loops.so email backend adapter."""

    BASE_URL = "https://app.loops.so/api/v1"

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.environ.get("LOOPS_API_KEY", "")
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def get_name(self) -> str:
        return "loops"

    def get_capabilities(self) -> dict:
        return {
            "sequences": True,
            "transactional": True,
            "events": True,
            "ab_testing": True,
            "webhooks": True,
            "contacts": True,
            "mailing_lists": True,
        }

    async def _request(self, method: str, path: str, data: dict = None) -> dict:
        """Make an API request to Loops."""
        async with httpx.AsyncClient() as client:
            url = f"{self.BASE_URL}{path}"
            resp = await client.request(
                method, url,
                headers=self.headers,
                json=data if data else None,
                timeout=30.0,
            )
            return resp.json()

    async def create_contact(
        self,
        email: str,
        first_name: str = None,
        properties: dict = None,
    ) -> dict:
        """
        Create a contact in Loops.

        Loops custom properties are top-level keys in the request body.
        """
        body = {"email": email}
        if first_name:
            body["firstName"] = first_name

        # Add custom properties
        if properties:
            for key, value in properties.items():
                # Map our standard properties to Loops fields
                if key == "first_name":
                    body["firstName"] = value
                elif key == "last_name":
                    body["lastName"] = value
                elif key == "source":
                    body["source"] = value
                else:
                    body[key] = value

        # Set source if not provided
        if "source" not in body:
            body["source"] = "openmail"

        result = await self._request("POST", "/contacts/create", body)
        return result

    async def update_contact(self, email: str, properties: dict) -> dict:
        """Update a contact's properties in Loops."""
        body = {"email": email}
        for key, value in properties.items():
            if key == "first_name":
                body["firstName"] = value
            elif key == "last_name":
                body["lastName"] = value
            else:
                body[key] = value

        result = await self._request("PUT", "/contacts/update", body)
        return result

    async def find_contact(self, email: str) -> Optional[dict]:
        """Find a contact by email."""
        result = await self._request("GET", f"/contacts/find?email={email}")
        if result and isinstance(result, list) and len(result) > 0:
            return result[0]
        return None

    async def delete_contact(self, email: str) -> bool:
        """Delete a contact from Loops."""
        result = await self._request("DELETE", "/contacts/delete", {"email": email})
        return result.get("success", False)

    async def send_event(
        self,
        email: str,
        event_name: str,
        properties: dict = None,
    ) -> dict:
        """
        Send an event to Loops to trigger a sequence.

        In Loops, events trigger "Loops" (automated sequences).
        The event name must match a configured event trigger in Loops.
        """
        body = {
            "email": email,
            "eventName": event_name,
        }
        if properties:
            body["eventProperties"] = properties

        result = await self._request("POST", "/events/send", body)
        return result

    async def send_transactional(
        self,
        email: str,
        template_id: str,
        data_variables: dict = None,
    ) -> dict:
        """
        Send a transactional email via Loops.

        template_id is the Loops transactional email ID.
        data_variables map to the data variables in the template.
        """
        body = {
            "email": email,
            "transactionalId": template_id,
            "addToAudience": True,
        }
        if data_variables:
            body["dataVariables"] = data_variables

        result = await self._request("POST", "/transactional", body)
        return result

    async def list_contacts(
        self,
        limit: int = 50,
        offset: int = 0,
        filters: dict = None,
    ) -> list:
        """List contacts from Loops."""
        params = f"?limit={limit}&offset={offset}"
        result = await self._request("GET", f"/contacts{params}")
        if isinstance(result, list):
            return result
        return result.get("contacts", [])
