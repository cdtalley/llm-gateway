"""Synthetic support-style workload with known intents.

Every request carries an ``intent`` id. Two prompts have the same intent when a correct answer
to one is a correct answer to the other (paraphrases, or the same question with a different
email address). Prompts that differ in an order number are *different* intents. That ground
truth is what lets the load test measure the cache's false-hit rate, not only its hit rate.

Everything is generated from a seed. No real customer text is used.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

FAQ: list[list[str]] = [
    [
        "How do I reset my password?",
        "I forgot my password, how can I reset it?",
        "What are the steps to reset a password?",
        "Help me reset my account password",
    ],
    [
        "How do I cancel my subscription?",
        "I want to cancel my subscription, what do I do?",
        "What is the process for cancelling a subscription?",
        "Cancel my plan, how?",
    ],
    [
        "What is your refund policy?",
        "Can I get a refund on my purchase?",
        "How do refunds work?",
        "Tell me about the refund policy",
    ],
    [
        "How do I update my billing address?",
        "Where can I change my billing address?",
        "I need to update the billing address on my account",
        "Change billing address, how?",
    ],
    [
        "What payment methods do you accept?",
        "Which payment methods can I use?",
        "Do you accept credit cards and PayPal?",
        "What ways can I pay for my order?",
    ],
    [
        "How long does shipping take?",
        "How many days will delivery take?",
        "What is the shipping time for my order?",
        "When will my package arrive?",
    ],
    [
        "Do you ship internationally?",
        "Can you ship to other countries?",
        "Is international shipping available?",
        "Do you deliver outside the country?",
    ],
    [
        "How do I contact customer support?",
        "What is the best way to reach support?",
        "How can I get in touch with your support team?",
        "Contact support, how?",
    ],
    [
        "How do I enable two-factor authentication?",
        "Where do I turn on two factor authentication?",
        "How can I set up 2FA on my account?",
        "Steps to enable two-factor login",
    ],
    [
        "How do I export my data?",
        "Can I download all of my data?",
        "What is the way to export my account data?",
        "Export my data, how?",
    ],
    [
        "How do I delete my account?",
        "I want to delete my account permanently, how?",
        "What are the steps for deleting an account?",
        "Delete account process",
    ],
    [
        "What are your business hours?",
        "When is your office open?",
        "What hours is support available?",
        "Tell me your opening hours",
    ],
    [
        "How do I change my email address?",
        "Where can I update the email on my account?",
        "I need to change my email address",
        "Update account email, how?",
    ],
    [
        "Is my data encrypted?",
        "Do you encrypt customer data?",
        "How is my data protected with encryption?",
        "Tell me about data encryption",
    ],
    [
        "How do I upgrade my plan?",
        "I want to upgrade to a higher plan, how?",
        "What are the steps to upgrade my subscription plan?",
        "Upgrade my plan, how?",
    ],
    [
        "How do I download an invoice?",
        "Where can I get a copy of my invoice?",
        "I need to download my invoice",
        "Download invoice, how?",
    ],
    [
        "Do you offer student discounts?",
        "Is there a discount for students?",
        "Can students get a lower price?",
        "Tell me about the student discount",
    ],
    [
        "How do I add a team member?",
        "Where do I invite a new teammate?",
        "What are the steps to add a user to my team?",
        "Add team member, how?",
    ],
    [
        "What is your uptime guarantee?",
        "Do you have an uptime SLA?",
        "How reliable is the service, what uptime do you guarantee?",
        "Tell me about the uptime SLA",
    ],
    [
        "How do I report a bug?",
        "Where can I report a problem with the product?",
        "I found a bug, how do I report it?",
        "Report a bug, how?",
    ],
]

COMPLEX: list[list[str]] = [
    [
        "Analyze the trade-offs between a monolith and microservices for a ten person team, step by step.",
        "Compare monolith versus microservices for a team of ten engineers and analyze the trade-offs step by step.",
        "Step by step, analyze monolith against microservices trade-offs for a ten person engineering team.",
    ],
    [
        "Write a function that merges overlapping intervals and explain its time complexity.",
        "Write a function to merge overlapping intervals, then explain the time complexity.",
        "Explain time complexity and write a function that merges overlapping intervals.",
    ],
    [
        "Debug this: a Python service leaks memory under load; give me a root cause analysis plan.",
        "A Python service leaks memory under load, debug it and give a root cause analysis plan.",
        "Give a root cause analysis plan to debug memory leaks in a Python service under load.",
    ],
    [
        "Design a rate limiter for an API gateway and compare token bucket with sliding window approaches.",
        "Compare token bucket and sliding window, then design a rate limiter for an API gateway.",
        "Design an API gateway rate limiter and compare the token bucket and sliding window approaches.",
    ],
    [
        "Evaluate the risks of migrating our primary database to a new region and design a rollback plan.",
        "Design a rollback plan and evaluate the risks of moving our primary database to a new region.",
        "Evaluate migration risks for moving the primary database region and design a rollback plan.",
    ],
    [
        "Optimize this SQL query that joins orders to customers on a ten million row table and critique the index design.",
        "Critique the index design and optimize a SQL query joining orders with customers on ten million rows.",
        "Optimize a SQL join of orders and customers over a ten million row table, then critique the indexes.",
    ],
    [
        "Derive the expected cost of retries with exponential backoff when each attempt fails with probability p.",
        "Derive expected retry cost under exponential backoff if each attempt fails with probability p.",
        "With failure probability p per attempt, derive the expected cost of exponential backoff retries.",
    ],
    [
        "Refactor a legacy billing module into smaller services and analyze the architecture risks.",
        "Analyze the architecture risks and refactor a legacy billing module into smaller services.",
        "Refactor the legacy billing module into services, analyzing architecture risks along the way.",
    ],
]

ORDER_STATUS = [
    "What is the status of order {n}?",
    "Where is my order {n}?",
    "Can you check on order {n} for me?",
]
ORDER_REFUND = [
    "Refund order {n}",
    "I want a refund for order {n}",
    "Please process a refund on order {n}",
]
RECEIPT_PII = [
    "Send the receipt for order {n} to {email}",
    "Email me the receipt for order {n}, my address is {email}",
    "Please forward the order {n} receipt to {email}",
]
CALLBACK_PII = [
    "My name is {name}, call me on {phone} about order {n}",
    "This is {name}. Please phone {phone} regarding order {n}",
]

FIRST = [
    "Maria",
    "Daniel",
    "Priya",
    "Jessica",
    "Michael",
    "Sarah",
    "Emily",
    "David",
    "Laura",
    "Kevin",
]
LAST = ["Lopez", "Okafor", "Raman", "Alvarez", "Brown", "Connor", "Nguyen", "Patel", "Kim", "Silva"]
DOMAINS = ["example.com", "mail.example.org", "corp.example.net"]


@dataclass(frozen=True)
class Prompt:
    text: str
    intent: str
    category: str  # faq, complex, order, pii
    pii_values: tuple[str, ...] = ()


def _zipf_weights(n: int, s: float = 0.9) -> list[float]:
    return [1.0 / (rank + 1) ** s for rank in range(n)]


def generate(count: int, seed: int = 42, order_pool: int = 40) -> list[Prompt]:
    rng = random.Random(seed)
    faq_w, cx_w = _zipf_weights(len(FAQ)), _zipf_weights(len(COMPLEX))
    order_w = _zipf_weights(order_pool)
    prompts: list[Prompt] = []
    for _ in range(count):
        roll = rng.random()
        if roll < 0.50:
            idx = rng.choices(range(len(FAQ)), faq_w)[0]
            prompts.append(Prompt(rng.choice(FAQ[idx]), f"faq-{idx}", "faq"))
        elif roll < 0.62:
            idx = rng.choices(range(len(COMPLEX)), cx_w)[0]
            prompts.append(Prompt(rng.choice(COMPLEX[idx]), f"complex-{idx}", "complex"))
        elif roll < 0.88:
            n = 10000 + rng.choices(range(order_pool), order_w)[0]
            kind = rng.choice(["status", "refund"])
            templates = ORDER_STATUS if kind == "status" else ORDER_REFUND
            prompts.append(Prompt(rng.choice(templates).format(n=n), f"{kind}-{n}", "order"))
        else:
            n = 10000 + rng.choices(range(order_pool), order_w)[0]
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            email = f"{name.split()[0].lower()}.{rng.randrange(1000, 9999)}@{rng.choice(DOMAINS)}"
            phone = f"({rng.randrange(201, 989)}) 555-{rng.randrange(1000, 9999)}"
            if rng.random() < 0.6:
                text = rng.choice(RECEIPT_PII).format(n=n, email=email)
                prompts.append(Prompt(text, f"receipt-{n}", "pii", (email,)))
            else:
                text = rng.choice(CALLBACK_PII).format(n=n, name=name, phone=phone)
                prompts.append(Prompt(text, f"callback-{n}", "pii", (name, phone)))
    return prompts
