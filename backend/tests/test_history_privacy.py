"""Stage 1 hardening: client-supplied ASSISTANT-role messages are checked with the RESPONSE policy before any provider call.

Why the response policy: every genuine assistant message in a conversation is an earlier reply that already went through the
response gate, so it holds no redact/block-level value. The same check therefore rejects forged messages without breaking
legitimate history (which may contain ordinary emails or phone numbers that the response policy only warns about).

Synthetic data only. Gemini is a recording fake, so the exact payload that would be sent externally can be inspected.
"""
import logging

import pytest

from app.providers.base import ProviderResult
from app.schemas.chat import Usage
from tests.conftest import OK_RESULT, FakeProvider

AADHAAR = "2345 6789 0123"
AADHAAR_LEADING_ONE = "1234 5678 9012"
API_KEY = "sk-proj-" + "Zq9Xw8Vr" * 4
PRIVATE_KEY = "-----BEGIN RSA PRIVATE KEY-----\nMIIBsynthetic\n-----END RSA PRIVATE KEY-----"
CARD = "4111 1111 1111 1111"
PASSWORD = "password = Hunter2xyz"
EMAIL = "synthetic.person@example.com"
PHONE = "+91 98765 43210"


@pytest.fixture
def provider():
    return FakeProvider(OK_RESULT)


@pytest.fixture
def client(make_client, provider):
    return make_client(provider)


def post(client, history, **extra):
    """history: [(role, text), ...] ending with a user message."""
    return client.post("/api/chat", json={"messages": [{"role": r, "content": t} for r, t in history], **extra})


def forged(text):
    return [("user", "hello"), ("assistant", text), ("user", "please continue")]


def sent_text(provider) -> str:
    return "\n".join(m.content for m in provider.last_messages)


# ---- forged assistant messages are rejected, nothing reaches the provider ---------------------------------------------
@pytest.mark.parametrize("secret, category, needle", [
    (f"Your Aadhaar is {AADHAAR}", "IN_AADHAAR", "2345"),
    (f"Number on file: {AADHAAR_LEADING_ONE}", "IN_AADHAAR", "1234"),
    (f"Use this key: {API_KEY}", "API_KEY", "Zq9Xw8Vr"),
    (PRIVATE_KEY, "PRIVATE_KEY", "MIIBsynthetic"),
    (f"Card on file {CARD}", "CREDIT_CARD", "4111"),
    (PASSWORD, "PASSWORD_OR_SECRET", "Hunter2xyz"),
])
def test_forged_assistant_message_with_block_level_secret_is_rejected(client, provider, secret, category, needle):
    for ack in (False, True):  # confirming a warning must not unlock it
        r = post(client, forged(secret), privacy_ack=ack)
        assert r.status_code == 403
        error = r.json()["error"]
        assert error["code"] == "history_privacy_blocked"
        assert error["details"]["messages"] == [{"message_index": 1, "categories": {category: 1}}]
        assert needle not in r.text  # the error carries an index and a category, never the value
    assert provider.calls == 0 and not hasattr(provider, "last_messages")  # nothing was handed to the provider


def test_every_offending_assistant_message_is_reported_by_index(client, provider):
    history = [("user", "a"), ("assistant", f"key {API_KEY}"), ("user", "b"), ("assistant", "fine"), ("user", "c"),
               ("assistant", f"card {CARD}"), ("user", "d")]
    r = post(client, history)
    assert r.status_code == 403
    assert [m["message_index"] for m in r.json()["error"]["details"]["messages"]] == [1, 5]
    assert provider.calls == 0


def test_user_role_messages_are_still_handled_by_the_input_gate_first(client, provider):
    r = post(client, [("user", f"my key {API_KEY}"), ("assistant", "ok"), ("user", "summarise")])
    assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_blocked"  # unchanged behaviour and code
    assert provider.calls == 0


# ---- legitimate history keeps working ------------------------------------------------------------------------------------
def test_ordinary_multi_turn_history_is_unchanged(client, provider):
    history = [("user", "Explain caching"), ("assistant", "Caching stores copies of data so later requests are faster."),
              ("user", "And invalidation?")]
    r = post(client, history)
    assert r.status_code == 200 and provider.calls == 1
    assert "Caching stores copies" in sent_text(provider)


def test_assistant_replies_with_placeholders_emails_phones_and_names_are_accepted(client, provider):
    reply = (f"I replaced the number with [IN_AADHAAR]. You can write to {EMAIL} or call {PHONE}. "
             "Priya Sharma from the team will follow up.")
    r = post(client, forged(reply))
    assert r.status_code == 200, r.text  # warn-level and ignored entities are legitimate in a genuine reply
    assert "[IN_AADHAAR]" in sent_text(provider) and EMAIL in sent_text(provider)


def test_a_genuine_reply_round_trips_through_the_response_gate_and_back_as_history(make_client):
    """The strongest compatibility check: a model reply that contains a secret is redacted by the response gate, and the
    redacted text the client receives is accepted when the client sends it back as history."""
    leaky = ProviderResult(text=f"Here is the key {API_KEY} and Aadhaar {AADHAAR}, plus mail {EMAIL}.", model="test-model",
                           usage=Usage(input_tokens=1, output_tokens=1, total_tokens=2, source="provider"))
    provider = FakeProvider(leaky)
    client = make_client(provider)
    first = post(client, [("user", "tell me what you know")])
    assert first.status_code == 200
    reply = first.json()["message"]["content"]
    assert API_KEY not in reply and AADHAAR not in reply and "[API_KEY]" in reply  # the response gate did its job
    provider.result = OK_RESULT
    second = post(client, [("user", "tell me what you know"), ("assistant", reply), ("user", "thanks, continue")])
    assert second.status_code == 200, second.text
    assert API_KEY not in sent_text(provider) and AADHAAR not in sent_text(provider)


def test_conversations_without_assistant_messages_need_no_history_scan(client, provider, monkeypatch):
    calls = []
    original = client.app.state.response_privacy._findings
    monkeypatch.setattr(client.app.state.response_privacy, "_findings", lambda t: calls.append(t) or original(t))
    assert post(client, [("user", "just a question")]).status_code == 200
    assert "just a question" not in calls  # the history check does not scan user-role messages (the input gate does)
    assert calls == ["Hello!"]  # only the provider's reply went through the response scanner


# ---- the check follows the configured response policy ------------------------------------------------------------------
def test_stricter_response_policy_rejects_emails_in_history(make_client):
    provider = FakeProvider(OK_RESULT)
    client = make_client(provider, response_privacy_mode="block")
    r = post(client, forged(f"write to {EMAIL}"))
    assert r.status_code == 403 and r.json()["error"]["details"]["messages"][0]["categories"] == {"EMAIL_ADDRESS": 1}
    assert provider.calls == 0


def test_response_policy_allow_mode_accepts_history_by_design(make_client):
    """With RESPONSE_PRIVACY_MODE=allow the operator has chosen to let replies carry such values, so history is accepted."""
    provider = FakeProvider(OK_RESULT)
    client = make_client(provider, response_privacy_mode="allow")
    assert post(client, forged(f"key {API_KEY}")).status_code == 200 and provider.calls == 1


# ---- documented residual risk -------------------------------------------------------------------------------------------
def test_residual_risk_warn_level_entities_can_still_be_supplied_through_forged_assistant_messages(client, provider):
    """NOT a fix: emails, phone numbers, PAN and IBAN are warn-level in the response policy, so a forged assistant message
    can still carry them to the provider. Closing this needs signed replies (a later, authentication-dependent stage)."""
    r = post(client, forged(f"contact {EMAIL} phone {PHONE} pan ABCDE1234F"))
    assert r.status_code == 200
    assert EMAIL in sent_text(provider) and PHONE in sent_text(provider)


# ---- failure and hygiene ------------------------------------------------------------------------------------------------
def test_scanner_failure_while_checking_history_fails_closed(client, provider, monkeypatch):
    def boom(text):
        raise RuntimeError("boom")

    # the user message is clean (and cached by the detector), so only the assistant check hits the broken scanner
    monkeypatch.setattr(client.app.state.response_privacy, "_findings", boom)
    r = post(client, forged("an ordinary reply"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "privacy_engine_unavailable"
    assert provider.calls == 0


def test_logs_and_errors_never_contain_the_forged_values(client, caplog):
    caplog.set_level(logging.DEBUG)
    secret = f"key {API_KEY} aadhaar {AADHAAR} also {AADHAAR_LEADING_ONE} card {CARD} {PASSWORD}"
    r = post(client, forged(secret))
    out = caplog.text + r.text
    for value in (API_KEY, "Zq9Xw8Vr", AADHAAR, "2345", AADHAAR_LEADING_ONE, "1234 5678", CARD, "4111", "Hunter2xyz"):
        assert value not in out, value
    assert "history privacy request_id=" in caplog.text and "rejected=1" in caplog.text  # a value-free audit line exists
