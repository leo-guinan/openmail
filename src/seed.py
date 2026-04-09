"""
OpenMail Seed — Load the AI for Lancaster welcome sequence.

Creates:
- Sequence: "AI for Lancaster Welcome"
- 7 emails with send delays
- 1 variant per email (plain text)
- Form: "Homepage PDF Download"
- Form: "Demo Request"
"""

import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.db import init_db, get_db

SEQUENCE_NAME = "AI for Lancaster Welcome"

EMAILS = [
    {
        "position": 0,
        "send_delay_days": 0,
        "subject": "Here's your book (and one thing to skip to first)",
        "body": """Hey {{first_name | default: "there"}},

Thanks for grabbing the book.

One tip: if you only read two chapters, make it Chapter 3 (free tools you can use today) and Chapter 9 (AI voice agents — the website of 2025). Everything else is context for those two.

If you have questions, just reply to this email. It goes to a real person. Me.

— Leo"""
    },
    {
        "position": 1,
        "send_delay_days": 2,
        "subject": "My track record is 42%",
        "body": """Hey {{first_name | default: "there"}},

Quick credibility check: I publish predictions before I know the outcomes. My hit rate is 42%. That means I'm wrong more than I'm right.

Why would you trust someone who's wrong more than half the time?

Because I publish the misses. Same weight as the hits. No hiding, no spin, no "my predictions were directionally correct."

Most AI consultants won't tell you their failure rate. I'm telling you mine because it's the only number that means anything.

The book is built the same way. If something doesn't work for a Lancaster business, I say so. If a tool is garbage, I say that too.

— Leo"""
    },
    {
        "position": 2,
        "send_delay_days": 4,
        "subject": "The one AI tool you should try this week (it's free)",
        "body": """Hey {{first_name | default: "there"}},

Chapter 3 in the book covers free tools. Here's the one that'll surprise you:

ChatGPT's free tier can write your weekly social media posts in 10 minutes. Not "AI-generated slop" — actual posts that sound like you, if you give it 3 examples of your past posts to learn from.

Here's the prompt:

"Here are 3 posts I've written. Match my tone and write 5 posts for next week about [topic]. Keep them under 200 words."

That's it. Try it. If it doesn't work, you lost 10 minutes. If it does, you just saved 2 hours a week.

More prompts like this at aiforlancaster.com/prompts

— Leo"""
    },
    {
        "position": 3,
        "send_delay_days": 6,
        "subject": "What a Lancaster restaurant told me about AI",
        "body": """Hey {{first_name | default: "there"}},

I talked to a restaurant owner on Main Street last month. They'd tried an AI scheduling tool. Cost $200/month.

It scheduled a dishwasher for a double shift on their day off. Nobody caught it until Friday night. Kitchen was a disaster.

The tool wasn't broken. It just didn't know that Sarah always works mornings because she picks up her kids at 3. That context lives in the owner's head, not in a database.

This is the gap Chapter 7 covers — the $0 AI audit. Before you buy anything, walk through your own business and figure out where the context lives. If it's in someone's head, AI needs that person in the loop. Period.

— Leo"""
    },
    {
        "position": 4,
        "send_delay_days": 10,
        "subject": "The website of 2025",
        "body": """Hey {{first_name | default: "there"}},

In 1998, every business needed a website. The ones that got one early had an advantage for years. The ones that waited lost customers to competitors who didn't.

AI voice agents are the website of 2025.

Not chatbots. Not "press 1 for sales." Actual voice conversations that know your business, answer your phone, and handle the routine stuff so you can focus on the complex stuff.

Chapter 9 in the book breaks down what they actually cost, how well they work, and whether your business needs one. It's the chapter I get the most emails about.

If you've read it already, you already know.

— Leo"""
    },
    {
        "position": 5,
        "send_delay_days": 14,
        "subject": "What if your counter could talk?",
        "body": """Hey {{first_name | default: "there"}},

We built something.

It's a speaker. You put it on your counter. It knows your hours, your menu, your services, your FAQ. It answers when customers ask questions. It reminds your staff about prep lists. It handles the after-hours calls you're currently missing.

It's pre-configured for your business type. Plug it in, it works. No monthly software fees beyond optional support.

We're doing free 15-minute demos in Lancaster. We bring the speaker to your business, plug it in, and show you what it does. No commitment.

If that sounds interesting: aiforlancaster.com/demo

If not, no hard feelings. The book is still free and the guides are still there.

— Leo"""
    },
    {
        "position": 6,
        "send_delay_days": 21,
        "subject": "One question",
        "body": """Hey {{first_name | default: "there"}},

One question — what's the thing in your business that takes the most time but shouldn't?

Scheduling? Answering the same phone calls? Writing social posts? Following up with customers?

Hit reply and tell me. I'll send you back a specific recommendation from the book for exactly that problem. No pitch, no strings.

— Leo"""
    },
]


def seed(db_path=None):
    """Seed the database with the welcome sequence."""
    init_db(db_path)
    conn = get_db(db_path)

    # Check if already seeded
    existing = conn.execute("SELECT id FROM sequences WHERE name = ?", (SEQUENCE_NAME,)).fetchone()
    if existing:
        print(f"Sequence '{SEQUENCE_NAME}' already exists (id={existing['id']}). Skipping.")
        conn.close()
        return existing["id"]

    # Create sequence
    cur = conn.execute("INSERT INTO sequences (name, description) VALUES (?, ?)",
                       (SEQUENCE_NAME, "7-email welcome sequence for PDF downloaders"))
    sequence_id = cur.lastrowid

    # Create emails and variants
    for email_data in EMAILS:
        cur = conn.execute(
            "INSERT INTO emails (sequence_id, position, send_delay_days) VALUES (?, ?, ?)",
            (sequence_id, email_data["position"], email_data["send_delay_days"])
        )
        email_id = cur.lastrowid

        cur = conn.execute(
            "INSERT INTO variants (email_id, subject, body) VALUES (?, ?, ?)",
            (email_id, email_data["subject"], email_data["body"])
        )
        variant_id = cur.lastrowid

        # Initialize bandit state for each outcome type
        for outcome_type in ["demo_request", "click", "open"]:
            conn.execute(
                "INSERT INTO bandit_state (variant_id, outcome_type) VALUES (?, ?)",
                (variant_id, outcome_type)
            )

        print(f"  Email {email_data['position']}: {email_data['subject'][:50]}...")

    # Create forms
    conn.execute("""
        INSERT INTO forms (name, sequence_id, fields, redirect_url)
        VALUES (?, ?, ?, ?)
    """, ("Homepage PDF Download", sequence_id,
          json.dumps(["first_name", "email_address", "source"]),
          "/?book=sent"))

    conn.execute("""
        INSERT INTO forms (name, sequence_id, fields, redirect_url)
        VALUES (?, ?, ?, ?)
    """, ("Demo Request", None,
          json.dumps(["business_name", "business_type", "pain_point", "first_name", "email_address", "phone", "source"]),
          "/demo/?success=true"))

    conn.commit()
    conn.close()

    print(f"\nSeeded: sequence_id={sequence_id}, 7 emails, 2 forms")
    return sequence_id


if __name__ == "__main__":
    seed()
