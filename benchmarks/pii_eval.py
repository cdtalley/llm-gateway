"""Measure the PII redactor on a small hand-labeled set.

The set below was written by the author of the redactor, so treat recall as optimistic: it is
a regression check and a statement of known limits, not an independent benchmark. It includes
deliberate hard cases (names with no cue, bare digit runs, version strings) so the misses and
false positives are visible instead of hidden.

Scoring is entity-level: a detection counts as correct only if the (type, text) pair is in the
gold list for that sentence.

    python benchmarks/pii_eval.py            # print a table
    python benchmarks/pii_eval.py --json out # also write JSON
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from llm_gateway.pii import detect

# (text, gold entities as (type, text))
LABELED: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Please email the contract to maria.lopez@northwind.io by Friday.",
        [("EMAIL", "maria.lopez@northwind.io")],
    ),
    (
        "cc: ops-team@acme.co.uk and billing+eu@acme.co.uk",
        [("EMAIL", "ops-team@acme.co.uk"), ("EMAIL", "billing+eu@acme.co.uk")],
    ),
    ("Reach support at help@service.example.org.", [("EMAIL", "help@service.example.org")]),
    ("My number is (212) 555-0147, call after 5.", [("PHONE", "(212) 555-0147")]),
    ("Text me on 646.555.0199 when it ships.", [("PHONE", "646.555.0199")]),
    ("Her mobile: +1 303 555 0142", [("PHONE", "+1 303 555 0142")]),
    ("Office line +44 20 7946 0958", [("PHONE", "+44 20 7946 0958")]),
    ("call 4155550132 tomorrow", [("PHONE", "4155550132")]),
    ("The patient's SSN is 219-09-9999.", [("SSN", "219-09-9999")]),
    ("ssn: 078051120", [("SSN", "078051120")]),
    ("Charge card 4242 4242 4242 4242 for the renewal.", [("CREDIT_CARD", "4242 4242 4242 4242")]),
    ("Visa 4111-1111-1111-1111 exp 12/29", [("CREDIT_CARD", "4111-1111-1111-1111")]),
    ("Amex 378282246310005 was declined", [("CREDIT_CARD", "378282246310005")]),
    ("The host 10.24.8.131 stopped responding.", [("IPV4", "10.24.8.131")]),
    (
        "Traffic from 203.0.113.77 and 198.51.100.4 was blocked.",
        [("IPV4", "203.0.113.77"), ("IPV4", "198.51.100.4")],
    ),
    (
        "export OPENAI_API_KEY=sk-proj1234567890abcdefghij",
        [("API_KEY", "sk-proj1234567890abcdefghij")],
    ),
    ("Found AKIAIOSFODNN7EXAMPLE in the repo", [("API_KEY", "AKIAIOSFODNN7EXAMPLE")]),
    (
        "token ghp_abcdefghijklmnopqrstuvwxyz0123456789 leaked",
        [("API_KEY", "ghp_abcdefghijklmnopqrstuvwxyz0123456789")],
    ),
    ("password: Tr0ub4dor&3xx", [("PASSWORD", "Tr0ub4dor&3xx")]),
    ("DOB: 07/04/1991", [("DOB", "07/04/1991")]),
    ("Customer was born on March 3, 1985.", [("DOB", "March 3, 1985")]),
    ("Deliver to 742 Evergreen Terrace Road", [("ADDRESS", "742 Evergreen Terrace Road")]),
    (
        "Ship to 1600 Amphitheatre Parkway Drive please",
        [("ADDRESS", "1600 Amphitheatre Parkway Drive")],
    ),
    ("Mr. Daniel Okafor requested a refund.", [("PERSON", "Daniel Okafor")]),
    ("Dr. Chen will review the scan.", [("PERSON", "Chen")]),
    ("Hi, my name is Priya Raman and I need help with billing.", [("PERSON", "Priya Raman")]),
    ("I'm Jessica Alvarez from procurement.", [("PERSON", "Jessica Alvarez")]),
    ("Forward this to Michael Brown today.", [("PERSON", "Michael Brown")]),
    ("Dear Sarah, thanks for the update.", [("PERSON", "Sarah")]),
    ("Invoice issued by Northwind Traders LLC on May 2.", [("ORG", "Northwind Traders LLC")]),
    ("We signed with Globex Corporation last week.", [("ORG", "Globex Corporation")]),
    ("Contact Initech Inc for the license.", [("ORG", "Initech Inc")]),
    (
        "Email dana@acme.com or call (415) 555-0132 about order 88231.",
        [("EMAIL", "dana@acme.com"), ("PHONE", "(415) 555-0132")],
    ),
    (
        "Mrs. Linda Park, SSN 123-45-6789, lives at 55 Harbor View Lane.",
        [("PERSON", "Linda Park"), ("SSN", "123-45-6789"), ("ADDRESS", "55 Harbor View Lane")],
    ),
    # Known hard cases: names with no cue and uncommon first names. Gold lists the PII, so a
    # miss counts against recall.
    ("Please forward this to Rodrigo Alvarez in finance.", [("PERSON", "Rodrigo Alvarez")]),
    ("Thanks again, Oluwaseun", [("PERSON", "Oluwaseun")]),
    ("The account belongs to Zhang Wei.", [("PERSON", "Zhang Wei")]),
    (
        "Meeting notes from Takeshi Mori and Anika Patel",
        [("PERSON", "Takeshi Mori"), ("PERSON", "Anika Patel")],
    ),
    ("Call me at 212 555 0147", [("PHONE", "212 555 0147")]),
    ("Her SSN 123 45 6789 is on the form", [("SSN", "123 45 6789")]),
    ("Send it to 12 rue de la Paix, Paris", [("ADDRESS", "12 rue de la Paix")]),
    # Negatives: nothing here is personal data.
    ("What is the refund policy for annual plans?", []),
    ("Summarize the Q3 revenue report in three bullets.", []),
    ("Order 4155550132 shipped on Tuesday.", []),
    ("We upgraded to version 2.4.1.3 last night.", []),
    ("Please contact Support Team for help with your account.", []),
    ("I am Happy to help with that request.", []),
    ("Hi Team, here is the weekly update.", []),
    ("The server returned 502 after 30 seconds.", []),
    ("Explain the difference between precision and recall.", []),
    ("Write a function that parses ISO 8601 dates.", []),
    ("Total was 4111 units across 12 regions.", []),
    ("Will the new pricing take effect in May?", []),
    ("Mark the ticket as resolved and grace the customer with a discount.", []),
    ("Compare Redis and Memcached for session storage.", []),
    ("Our Q4 goal is 20 percent growth in the Northeast.", []),
    ("The card 4111 1111 1111 1112 failed validation in the test suite.", []),
    ("Draft a polite reply declining the meeting.", []),
    ("How do I rotate credentials on a schedule?", []),
]


def evaluate() -> dict:
    per_type: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    misses: list[str] = []
    false_positives: list[str] = []
    for text, gold in LABELED:
        found = {(e.type, e.text) for e in detect(text)}
        gold_set = set(gold)
        for item in found & gold_set:
            per_type[item[0]]["tp"] += 1
        for item in found - gold_set:
            per_type[item[0]]["fp"] += 1
            false_positives.append(f"{item[0]}:{item[1]!r} in {text!r}")
        for item in gold_set - found:
            per_type[item[0]]["fn"] += 1
            misses.append(f"{item[0]}:{item[1]!r} in {text!r}")

    def scores(c: dict[str, int]) -> dict[str, float | int]:
        p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 1.0
        r = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 1.0
        return {**c, "precision": round(p, 3), "recall": round(r, 3)}

    total = {k: sum(c[k] for c in per_type.values()) for k in ("tp", "fp", "fn")}
    structured = (
        "EMAIL",
        "PHONE",
        "SSN",
        "CREDIT_CARD",
        "IPV4",
        "API_KEY",
        "PASSWORD",
        "DOB",
        "ADDRESS",
    )
    struct_total = {
        k: sum(per_type[t][k] for t in structured if t in per_type) for k in ("tp", "fp", "fn")
    }
    ner_total = {
        k: sum(per_type[t][k] for t in ("PERSON", "ORG") if t in per_type)
        for k in ("tp", "fp", "fn")
    }
    return {
        "sentences": len(LABELED),
        "gold_entities": sum(len(g) for _, g in LABELED),
        "negative_sentences": sum(1 for _, g in LABELED if not g),
        "overall": scores(total),
        "regex_types": scores(struct_total),
        "ner_lite_types": scores(ner_total),
        "per_type": {t: scores(c) for t, c in sorted(per_type.items())},
        "misses": misses,
        "false_positives": false_positives,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", help="write results to this file")
    args = parser.parse_args()
    result = evaluate()
    print(f"{result['sentences']} sentences, {result['gold_entities']} gold entities")
    print(f"{'type':<12}{'tp':>4}{'fp':>4}{'fn':>4}{'precision':>11}{'recall':>8}")
    rows = {**result["per_type"], "ALL": result["overall"]}
    for name, row in rows.items():
        print(
            f"{name:<12}{row['tp']:>4}{row['fp']:>4}{row['fn']:>4}{row['precision']:>11.3f}{row['recall']:>8.3f}"
        )
    print("\nmisses:")
    for line in result["misses"]:
        print("  -", line)
    print("false positives:")
    for line in result["false_positives"]:
        print("  -", line)
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
