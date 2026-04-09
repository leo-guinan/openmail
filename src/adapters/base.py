"""
OpenMail Adapter Interface

Every email backend implements this protocol.
The intelligence layer (bandit, outcomes) works the same
regardless of which backend is plugged in.

To add a new backend:
1. Create a class that inherits from EmailAdapter
2. Implement all methods
3. Register it in src/adapters/__init__.py
"""

from abc import ABC, abstractmethod
from typing import Optional


class EmailAdapter(ABC):
    """
    Abstract base class for email backend adapters.

    Each method maps to a capability that the email service provides.
    The intelligence layer calls these methods — it never touches
    the backend API directly.
    """

    @abstractmethod
    async def create_contact(
        self,
        email: str,
        first_name: Optional[str] = None,
        properties: Optional[dict] = None,
    ) -> dict:
        """
        Create or upsert a contact.

        Returns: {"id": "...", "email": "...", ...}
        """
        ...

    @abstractmethod
    async def update_contact(
        self,
        email: str,
        properties: dict,
    ) -> dict:
        """
        Update a contact's properties.

        Returns: {"success": true/false, ...}
        """
        ...

    @abstractmethod
    async def find_contact(self, email: str) -> Optional[dict]:
        """
        Find a contact by email.

        Returns: contact dict or None
        """
        ...

    @abstractmethod
    async def delete_contact(self, email: str) -> bool:
        """
        Delete a contact.

        Returns: True if deleted
        """
        ...

    @abstractmethod
    async def send_event(
        self,
        email: str,
        event_name: str,
        properties: Optional[dict] = None,
    ) -> dict:
        """
        Send an event that triggers sequence enrollment.

        This is the primary way contacts enter sequences.
        Example: send_event("sarah@bakery.com", "pdf_downloaded")

        Returns: {"success": true/false, ...}
        """
        ...

    @abstractmethod
    async def send_transactional(
        self,
        email: str,
        template_id: str,
        data_variables: Optional[dict] = None,
    ) -> dict:
        """
        Send a one-off transactional email.

        Used for follow-ups, demo confirmations, etc.
        template_id identifies which email template to use.

        Returns: {"success": true/false, ...}
        """
        ...

    @abstractmethod
    async def list_contacts(
        self,
        limit: int = 50,
        offset: int = 0,
        filters: Optional[dict] = None,
    ) -> list:
        """
        List contacts, optionally filtered.

        Returns: list of contact dicts
        """
        ...

    @abstractmethod
    def get_name(self) -> str:
        """Return the adapter name (e.g., 'loops', 'ses', 'kit')."""
        ...

    @abstractmethod
    def get_capabilities(self) -> dict:
        """
        Return what this backend supports.

        Example:
        {
            "sequences": True,
            "transactional": True,
            "events": True,
            "ab_testing": True,
            "webhooks": True,
        }
        """
        ...
