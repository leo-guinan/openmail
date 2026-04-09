"""
OpenMail Database — SQLite schema and operations.

Tables:
  subscribers  — people who signed up
  sequences    — named email sequences (e.g., "AI for Lancaster Welcome")
  emails       — individual emails within a sequence
  variants     — content variants for A/B testing (subject + body)
  enrollments  — subscriber → sequence mapping with state
  sends        — every email sent (which variant, when, to whom)
  outcomes     — outcome signals (open, click, demo, sale)
  forms        — form configurations for embed endpoints
  bandit_state — Thompson sampling alpha/beta per variant
"""

import sqlite3
import os
from pathlib import Path
from datetime import datetime

DB_PATH = os.environ.get("OPENMAIL_DB", str(Path(__file__).parent.parent / "openmail.db"))


def get_db(db_path: str = None) -> sqlite3.Connection:
    """Get a database connection with WAL mode for concurrent reads."""
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str = None):
    """Create all tables if they don't exist."""
    conn = get_db(db_path)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS subscribers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            first_name TEXT,
            fields JSON DEFAULT '{}',
            tags TEXT DEFAULT '[]',
            engagement_score REAL DEFAULT 0.0,
            best_send_hour INTEGER DEFAULT 9,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS sequences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            active BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sequence_id INTEGER NOT NULL REFERENCES sequences(id),
            position INTEGER NOT NULL,
            send_delay_days INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(sequence_id, position)
        );

        CREATE TABLE IF NOT EXISTS variants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email_id INTEGER NOT NULL REFERENCES emails(id),
            subject TEXT NOT NULL,
            body TEXT NOT NULL,
            weight REAL DEFAULT 1.0,
            active BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS enrollments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
            sequence_id INTEGER NOT NULL REFERENCES sequences(id),
            current_position INTEGER DEFAULT 0,
            status TEXT DEFAULT 'active' CHECK(status IN ('active', 'paused', 'completed', 'cancelled')),
            enrolled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            completed_at TIMESTAMP,
            UNIQUE(subscriber_id, sequence_id)
        );

        CREATE TABLE IF NOT EXISTS sends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            enrollment_id INTEGER NOT NULL REFERENCES enrollments(id),
            variant_id INTEGER NOT NULL REFERENCES variants(id),
            email_position INTEGER NOT NULL,
            sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            delivered_at TIMESTAMP,
            opened_at TIMESTAMP,
            clicked_at TIMESTAMP,
            unsubscribed_at TIMESTAMP,
            bounced_at TIMESTAMP,
            bounce_type TEXT CHECK(bounce_type IN ('hard', 'soft', NULL)),
            ses_message_id TEXT
        );

        CREATE TABLE IF NOT EXISTS outcomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
            send_id INTEGER REFERENCES sends(id),
            outcome_type TEXT NOT NULL CHECK(outcome_type IN ('open', 'click', 'demo_page', 'demo_request', 'demo_completed', 'purchase')),
            outcome_value REAL DEFAULT 1.0,
            metadata JSON DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS forms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            sequence_id INTEGER REFERENCES sequences(id),
            fields JSON DEFAULT '[]',
            redirect_url TEXT,
            active BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS bandit_state (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            variant_id INTEGER NOT NULL REFERENCES variants(id),
            outcome_type TEXT NOT NULL DEFAULT 'demo_request',
            alpha REAL DEFAULT 1.0,
            beta REAL DEFAULT 1.0,
            pulls INTEGER DEFAULT 0,
            successes INTEGER DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(variant_id, outcome_type)
        );

        -- Indexes
        CREATE INDEX IF NOT EXISTS idx_subscribers_email ON subscribers(email);
        CREATE INDEX IF NOT EXISTS idx_enrollments_status ON enrollments(status);
        CREATE INDEX IF NOT EXISTS idx_enrollments_subscriber ON enrollments(subscriber_id);
        CREATE INDEX IF NOT EXISTS idx_sends_sent_at ON sends(sent_at);
        CREATE INDEX IF NOT EXISTS idx_sends_enrollment ON sends(enrollment_id);
        CREATE INDEX IF NOT EXISTS idx_outcomes_subscriber ON outcomes(subscriber_id);
        CREATE INDEX IF NOT EXISTS idx_outcomes_type ON outcomes(outcome_type);
        CREATE INDEX IF NOT EXISTS idx_bandit_variant ON bandit_state(variant_id);
    """)
    conn.commit()
    conn.close()
    return True


def migrate(db_path: str = None):
    """Run migrations. Currently just init_db."""
    return init_db(db_path)


if __name__ == "__main__":
    init_db()
    print(f"Database initialized at {DB_PATH}")
