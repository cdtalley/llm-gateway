from __future__ import annotations

import pytest

from llm_gateway.models import Message
from llm_gateway.pii import Redactor, detect, luhn_valid, restore


def types(text: str) -> list[tuple[str, str]]:
    return [(e.type, e.text) for e in detect(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("mail jane.doe+billing@example.co.uk now", ("EMAIL", "jane.doe+billing@example.co.uk")),
        ("call (415) 555-0132 today", ("PHONE", "(415) 555-0132")),
        ("reach me at 415-555-0132", ("PHONE", "415-555-0132")),
        ("intl +44 20 7946 0958 please", ("PHONE", "+44 20 7946 0958")),
        ("my phone: 4155550132", ("PHONE", "4155550132")),
        ("SSN 123-45-6789 on file", ("SSN", "123-45-6789")),
        ("ssn is 123456789", ("SSN", "123456789")),
        ("card 4111 1111 1111 1111 expires", ("CREDIT_CARD", "4111 1111 1111 1111")),
        ("server 192.168.10.44 is down", ("IPV4", "192.168.10.44")),
        ("key sk-abcdEFGH1234567890abcdEF", ("API_KEY", "sk-abcdEFGH1234567890abcdEF")),
        ("aws AKIAIOSFODNN7EXAMPLE leaked", ("API_KEY", "AKIAIOSFODNN7EXAMPLE")),
        ("password: hunter2hunter", ("PASSWORD", "hunter2hunter")),
        ("DOB: 03/14/1988", ("DOB", "03/14/1988")),
        ("ship to 1600 Pennsylvania Avenue", ("ADDRESS", "1600 Pennsylvania Avenue")),
        ("Dr. Alice Moreno signed", ("PERSON", "Alice Moreno")),
        ("my name is Priya Raman and", ("PERSON", "Priya Raman")),
        ("Ask Sarah Connor about it", ("PERSON", "Sarah Connor")),
        ("invoice from Acme Robotics Inc was late", ("ORG", "Acme Robotics Inc")),
    ],
)
def test_detects_expected_entity(text: str, expected: tuple[str, str]) -> None:
    assert expected in types(text)


def test_jwt_detected() -> None:
    token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r"
    assert ("JWT", token) in types(f"bearer {token}")


@pytest.mark.parametrize(
    "text",
    [
        "order 4155550132 shipped",  # bare 10 digits with no phone cue
        "version 1.2.3 released",
        "Please contact Support Team for help",
        "I am Happy to help with that",
        "Hi Team, here is the update",
        "The quarterly revenue was 4111 units",
        "will mark the ticket as done",  # lowercase ordinary words that are also names
        "card 4111 1111 1111 1112 is not valid",  # fails the Luhn check
        "SSN 000-12-3456 and 666-12-3456 are impossible",
    ],
)
def test_no_false_positive(text: str) -> None:
    assert detect(text) == []


def test_luhn() -> None:
    assert luhn_valid("4111111111111111")
    assert not luhn_valid("4111111111111112")


def test_overlap_prefers_higher_priority() -> None:
    # A 16-digit Luhn-valid number must be a card, not a phone number.
    found = types("pay with 4111-1111-1111-1111")
    assert found == [("CREDIT_CARD", "4111-1111-1111-1111")]


def test_tags_are_stable_and_reversible() -> None:
    redactor = Redactor()
    msgs = (
        Message("system", "You are support."),
        Message("user", "Email bob@acme.com or BOB@acme.com, cc amy@acme.com. Call 415-555-0132."),
    )
    result = redactor.redact_messages(msgs)
    redacted = result.messages[1].content
    assert "bob@acme.com" not in redacted.lower()
    assert redacted.count("[EMAIL_1]") == 2  # same value, same tag, case-insensitive
    assert "[EMAIL_2]" in redacted and "[PHONE_1]" in redacted
    assert result.counts["EMAIL"] == 3
    assert restore(redacted, result.mapping).count("bob@acme.com") == 2
    assert result.messages[0].content == "You are support."


def test_restore_leaves_unknown_tags() -> None:
    assert restore("see [EMAIL_9]", {"[EMAIL_1]": "a@b.co"}) == "see [EMAIL_9]"


def test_sensitive_flag() -> None:
    redactor = Redactor()
    assert redactor.redact_messages([Message("user", "ssn 123-45-6789")]).found_sensitive
    assert not redactor.redact_messages([Message("user", "mail a@b.co")]).found_sensitive


def test_ner_can_be_disabled() -> None:
    assert detect("Ask Sarah Connor", ner=False) == []
