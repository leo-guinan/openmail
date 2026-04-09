"""
OpenMail — Agent-native email platform with self-optimizing learning loops.

Usage:
    from openmail import OpenMail
    mail = OpenMail(backend="loops")
    await mail.create_contact("sarah@bakery.com", first_name="Sarah")
    await mail.send_event("sarah@bakery.com", "pdf_downloaded")
    mail.record_outcome("sarah@bakery.com", "demo_request")
    best = mail.select_variant(["subject_a", "subject_b"])
"""

import os
from .core import bandit, outcomes
from .adapters.base import EmailAdapter
from .adapters.loops import LoopsAdapter
from .adapters.ses import SESAdapter


def get_backend(name: str = None) -> EmailAdapter:
    """Get an email backend adapter by name."""
    name = name or os.environ.get("OPENMAIL_BACKEND", "loops")
    if name == "loops":
        return LoopsAdapter()
    elif name == "ses":
        return SESAdapter()
    else:
        raise ValueError(f"Unknown backend: {name}. Available: loops, ses")
