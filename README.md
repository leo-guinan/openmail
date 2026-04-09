# OpenMail

Agent-native email platform with self-optimizing learning loops.
Plugs into any email backend. Learns from business outcomes.

## What This Is

An intelligence layer that sits between your agent and your email service.
The agent sends events. The backend sends emails. OpenMail tracks what
actually converts and optimizes automatically.

```
Agent API → Intelligence Layer → Email Backend → Outcomes → Bandit → Smarter next send
```

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                   Agent API (FastAPI)                │
│  create_contact, send_event, record_outcome, ...    │
└──────────────────────┬──────────────────────────────┘
                       │
┌──────────────────────▼──────────────────────────────┐
│               Intelligence Layer                     │
│  ┌─────────────────┐  ┌──────────────────────────┐  │
│  │ Thompson Bandit  │  │ Outcome Tracker          │  │
│  │ Picks best       │  │ email → click → demo     │  │
│  │ variant per send │  │ → purchase signal chain  │  │
│  └─────────────────┘  └──────────────────────────┘  │
└──────────────────────┬──────────────────────────────┘
                       │
┌──────────────────────▼──────────────────────────────┐
│              Backend Adapter (swappable)             │
│  ┌──────────┐  ┌─────┐  ┌───────┐  ┌─────────────┐ │
│  │  Loops   │  │ SES │  │  Kit  │  │  Your Own   │ │
│  └──────────┘  └─────┘  └───────┘  └─────────────┘ │
└─────────────────────────────────────────────────────┘
```

## Backends

| Backend | Sequences | Transactional | Events | A/B | Setup |
|---------|-----------|---------------|--------|-----|-------|
| **Loops** | ✅ | ✅ | ✅ | ✅ | Set `LOOPS_API_KEY` |
| **SES** | ❌ (OpenMail) | ✅ | ❌ | ❌ (OpenMail) | Set AWS creds |
| **Kit** | 🚧 | 🚧 | 🚧 | 🚧 | Coming soon |
| **Mailgun** | 🚧 | 🚧 | 🚧 | 🚧 | Coming soon |

To add a backend, implement `src/adapters/base.py::EmailAdapter`.

## The Learning Loop

```
1. Agent sends event → backend enrolls contact in sequence
2. Backend sends email → webhook back to OpenMail
3. OpenMail records outcome (opened → clicked → demo → sale)
4. Bandit updates probabilities
5. Next send uses the winning variant
6. Repeat. Gets smarter every cycle.
```

**What the bandit optimizes:**
- Subject lines
- Content variants
- Send timing
- Sequence length
- Business-type segmentation

**What it optimizes FOR:**
- Not opens (vanity metric)
- Not clicks (weak signal)
- **Demo requests** (strong signal)
- **Purchases** (strongest signal)

## Quick Start

```bash
pip install fastapi uvicorn httpx

# With Loops
export LOOPS_API_KEY=your_key
export OPENMAIL_BACKEND=loops
python -m src.api

# With AWS SES
export AWS_ACCESS_KEY_ID=xxx
export AWS_SECRET_ACCESS_KEY=xxx
export OPENMAIL_BACKEND=ses
python -m src.api
```

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/contacts` | POST | Create a contact |
| `/api/contacts/{email}` | GET | Get a contact |
| `/api/events` | POST | Send event to trigger sequence |
| `/api/transactional` | POST | Send one-off email |
| `/api/outcomes` | POST | Record outcome signal |
| `/api/outcomes/stats` | GET | Get outcome statistics |
| `/api/bandit/select` | POST | Select best variant |
| `/api/bandit/leaderboard` | GET | Top-performing variants |
| `/api/bandit/export` | POST | Export learning data |
| `/api/bandit/import` | POST | Import from another city |
| `/webhooks/loops` | POST | Receive Loops webhooks |
| `/webhooks/demo` | POST | Receive demo form submissions |
| `/api/health` | GET | Health check |

## Fork Model

Each city gets its own OpenMail instance. Learning propagates through
exported bandit state — not subscriber data.

```
Lancaster (3 months of data)
  → export_bandit_state()
  → Dayton imports with 20% weight
  → Dayton starts smarter than cold
```

## For the aiforlancaster.com Model

1. Set up Loops with your event triggers and sequences
2. Point OpenMail at Loops: `OPENMAIL_BACKEND=loops`
3. Wire demo page form to `/webhooks/demo`
4. Agent creates contacts and sends events via API
5. Bandit learns which emails convert to demos
6. Fork for next city: export → import → localizes

## Adding a Backend

```python
from src.adapters.base import EmailAdapter

class MyBackend(EmailAdapter):
    def get_name(self) -> str:
        return "my_backend"

    def get_capabilities(self) -> dict:
        return {"sequences": True, "transactional": True, ...}

    async def create_contact(self, email, first_name=None, properties=None):
        # Call your backend's API
        ...

    async def send_event(self, email, event_name, properties=None):
        # Trigger your backend's sequence
        ...

    # ... implement all methods from base.py
```

Register in `src/__init__.py` and you're done.

## Files

```
src/
├── api.py              # FastAPI server (agent interface)
├── core/
│   ├── bandit.py       # Thompson sampling multi-armed bandit
│   └── outcomes.py     # Outcome tracking + signal chain
├── adapters/
│   ├── base.py         # Abstract adapter interface
│   ├── loops.py        # Loops.so adapter
│   └── ses.py          # AWS SES adapter
└── __init__.py
```

## License

MIT
