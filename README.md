# OpenMail — Agent-Native Email Platform

Self-optimizing email sequences for local business distribution.
Built for the aiforlancaster.com model. Forkable for any town.

## What This Is

An email platform where an AI agent IS the interface. No UI required.
Create sequences, compose emails, configure automations — all via API.
The system learns from business outcomes (not opens) and optimizes automatically.

## Architecture

```
Form submission
  → Subscriber created
  → Enrolled in sequence
  → Queue worker picks up next email
  → Thompson sampler selects best variant
  → SES sends email
  → Outcome tracked (open → click → demo → sale)
  → Bandit updates probabilities
  → Next send is smarter
```

## Stack

- **Database:** SQLite (migrate to Postgres when needed)
- **API:** FastAPI (Python)
- **Email sending:** AWS SES
- **Learning engine:** Thompson sampling multi-armed bandit
- **Queue:** SQLite-backed job queue (simple, no Redis needed)

## Components

| Component | File | Description |
|-----------|------|-------------|
| Database | `src/db.py` | Schema + migrations |
| Models | `src/models.py` | Subscriber, Sequence, Email, Send, Outcome |
| API | `src/api.py` | REST endpoints for agent + form submissions |
| Sender | `src/sender.py` | SES integration |
| Queue | `src/queue.py` | Email scheduling + delivery |
| Bandit | `src/bandit.py` | Thompson sampling optimizer |
| Outcomes | `src/outcomes.py` | Outcome tracking + signal chain |
| Fork | `src/fork.py` | Multi-tenant support for forked cities |

## Quick Start

```bash
pip install fastapi uvicorn boto3 aiosqlite
python -m src.api
```

## Design Decisions

1. **Plain text only.** HTML emails are a deliverability risk and a maintenance burden. Plain text converts better for local business audiences.

2. **Outcome-weighted learning.** Opens are noise. Demo bookings are signal. The bandit optimizes for the strongest outcome available in the chain.

3. **Per-subscriber send time.** Learned from engagement history, not guessed from averages.

4. **Forkable.** Each city gets its own instance. Learning propagates through shared templates, not shared data.

5. **Agent-first API.** Every operation is a REST endpoint. The agent composes the emails, sets the delays, configures the triggers. No UI needed.
