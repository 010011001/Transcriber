"""A reply cut off mid-marker must not leak, and must still count as the check-in.

Reported with a screenshot 2026-08-04. The markers sit at the very END of a
reply, which is exactly where the token budget runs out, so a long reply
produced a dangling "[[ASK_IF" that matched neither marker regex. One gap, two
visible bugs:

  1. the fragment was printed to the visitor
  2. has_ask stayed False, so the session never recorded the check-in and the
     assistant asked "anything else?" AGAIN right after they said "No, nothing."
"""
import pytest

from app.services import voice_agent_service as VA


# ── the fragment must never reach a screen ─────────────────────────────────

@pytest.mark.parametrize("fragment", [
    "[[ASK_IF",
    "[[ASK_IF_DON",
    "[[ASK",
    "[[",
    "[[END_CH",
    "[[END",
])
def test_a_truncated_marker_is_stripped(fragment):
    reply = f"Is there anything else I can assist you with? {fragment}"
    clean, _, _ = VA.split_end_signal(reply)
    assert "[[" not in clean, f"leaked {fragment!r} to the visitor"
    assert clean.endswith("?"), clean


def test_the_exact_reply_from_the_screenshot():
    reply = ("No problem—you can call (555) 123-4567 during our office hours and "
             "our staff will help set up the Tuesday 4 pm appointment. Is there "
             "anything else I can assist you with? [[ASK_IF")
    clean, asked, ended = VA.split_end_signal(reply, already_asked=False)
    assert "[[" not in clean
    assert asked is True, "the check-in was not recorded — it will ask again"
    assert ended is False


# ── and it must count as the check-in ──────────────────────────────────────

def test_a_truncated_ask_records_the_checkin():
    _, asked, ended = VA.split_end_signal("Anything else? [[ASK_IF", already_asked=False)
    assert asked is True and ended is False


def test_the_visitor_saying_no_after_a_truncated_ask_closes_the_session():
    """The whole point: with the check-in recorded, 'No, nothing.' now ends it
    instead of triggering the same question a second time."""
    _, asked, ended = VA.split_end_signal(
        "Take care and have a great day!", already_asked=True, user_text="No, nothing.")
    assert asked is True and ended is True


def test_a_truncated_END_still_closes_when_already_asked():
    _, asked, ended = VA.split_end_signal(
        "Take care! [[END_CH", already_asked=True, user_text="bye")
    assert asked is True and ended is True


def test_an_ambiguous_fragment_never_hangs_up():
    """'[[' alone could be either. Guessing END would hang up on someone who
    may still be typing, so the session stays open — that is the property that
    matters here.

    It also does not record a check-in, because "Sure thing." asks nothing. A
    reply that asked nothing must never arm the close: that is exactly how a
    real booking ended when "Do you have any notes?" was tagged as the check-in
    and the caller answered "none". Worst case this costs one extra polite
    exchange, which is the side the whole close path errs on.
    """
    _, asked, ended = VA.split_end_signal("Sure thing. [[", already_asked=False)
    assert ended is False
    assert asked is False


def test_a_truncated_fragment_after_a_REAL_check_in_still_counts():
    """The safe default only withholds the flag when nothing was asked."""
    _, asked, ended = VA.split_end_signal(
        "Is there anything else I can help you with? [[", already_asked=False)
    assert asked is True and ended is False


# ── it must not eat real content ───────────────────────────────────────────

def test_brackets_in_the_middle_of_a_reply_are_left_alone():
    reply = "Use the [[template]] on our site and let me know how it goes."
    clean, asked, ended = VA.split_end_signal(reply)
    assert clean == reply
    assert asked is False and ended is False


def test_a_complete_marker_still_behaves_exactly_as_before():
    clean, asked, ended = VA.split_end_signal(f"Anything else? {VA.ASK_MARKER}")
    assert clean == "Anything else?" and asked is True and ended is False

    clean, asked, ended = VA.split_end_signal(
        f"Bye! {VA.END_MARKER}", already_asked=True)
    assert clean == "Bye!" and asked is True and ended is True


def test_a_long_bracketed_run_is_not_treated_as_a_marker():
    """Bounded so a stray '[[' early in a long reply cannot swallow the rest."""
    reply = "Here is a note [[" + "x" * 200
    clean, _, _ = VA.split_end_signal(reply)
    assert clean.endswith("x"), "truncation guard ate real content"


# ── spoken-form rules reach the model ──────────────────────────────────────

def test_voice_prompt_teaches_digit_by_digit_phone_numbers():
    system, _ = VA.build_prompt("hi", [], "persona", channel=VA.VOICE_CHANNEL)
    low = system.lower()
    assert "one digit at a time" in low
    assert "monday to friday" in low
    assert "five hundred" in low        # the exact wrong form, called out


def test_voice_prompt_keeps_ordinary_numbers_normal():
    """Reading every number digit-by-digit would turn $20 into 'two zero'."""
    system, _ = VA.build_prompt("hi", [], "persona", channel=VA.VOICE_CHANNEL)
    low = system.lower()
    assert "prices" in low and "spoken normally" in low


def test_chat_prompt_expands_day_abbreviations_but_keeps_digits():
    system, _ = VA.build_prompt("hi", [], "persona", channel=VA.CHAT_CHANNEL)
    low = system.lower()
    assert "monday to friday" in low
    assert "one digit at a time" not in low, \
        "chat is read on a screen — digit-splitting a phone number there is wrong"


# ── the bolted-on check-in ───────────────────────────────────────────────────
#
# _CLOSING_RULE asks for "anything else?" only when the person seems finished,
# and only with a marker. The model appends it to nearly every reply instead.
# On the no-marker path nothing downstream reads it, so it is pure noise — and
# spoken aloud it costs two seconds on every turn.

def test_bolted_on_check_in_is_dropped_when_there_is_no_marker():
    clean, asked, ended = VA.split_end_signal(
        "We're open Monday to Friday, 8am to 6pm. "
        "Is there anything else I can help you with?",
        already_asked=False)
    assert clean == "We're open Monday to Friday, 8am to 6pm."
    assert (asked, ended) == (False, False)


def test_a_reply_that_is_only_the_check_in_survives():
    """Stripping everything would send an empty message."""
    clean, _, _ = VA.split_end_signal("Is there anything else I can help you with?",
                                      already_asked=False)
    assert clean == "Is there anything else I can help you with?"


def test_the_check_in_mid_reply_is_left_alone():
    """Not a sign-off — it is how the sentence is worded."""
    reply = ("Is there anything else I can help you with before I book that? "
             "I'll need your phone number.")
    clean, _, _ = VA.split_end_signal(reply, already_asked=False)
    assert clean == reply


def test_a_genuine_close_still_keeps_its_question():
    """With ASK_MARKER the check-in is the whole point — stripping it would
    leave a reply that closes the session having asked nothing."""
    clean, asked, ended = VA.split_end_signal(
        "Glad I could help. Is there anything else I can help you with? "
        + VA.ASK_MARKER, already_asked=False)
    assert "anything else" in clean
    assert asked is True and ended is False


def test_end_marker_path_still_appends_the_fallback_ask():
    """The END path must be untouched: it hung up on a live caller once."""
    clean, asked, ended = VA.split_end_signal(
        "Thanks, goodbye. " + VA.END_MARKER, already_asked=False)
    assert "anything else" in clean.lower()
    assert asked is True and ended is False


def test_a_question_of_its_own_is_never_stripped():
    reply = "What time on Saturday suits you?"
    clean, _, _ = VA.split_end_signal(reply, already_asked=False)
    assert clean == reply


def test_stripping_preserves_markdown_layout():
    """Chat and widget replies are markdown. An earlier version of this strip
    split the reply into sentences and rejoined with spaces, which flattened a
    priced bullet list onto one line — the exact shape of a real pricing reply."""
    reply = (
        "Our plans are simple:\n\n"
        "* **Starter** - $49 per vehicle per month\n"
        "* **Pro** - $149 per vehicle per month\n\n"
        "Is there anything else I can help you with?"
    )
    clean, _, _ = VA.split_end_signal(reply, already_asked=False)
    assert clean == (
        "Our plans are simple:\n\n"
        "* **Starter** - $49 per vehicle per month\n"
        "* **Pro** - $149 per vehicle per month"
    )


def test_stripping_removes_the_whole_sentence_not_just_the_match():
    clean, _, _ = VA.split_end_signal(
        "You're all set for Saturday. So, is there anything more I can do for you?",
        already_asked=False)
    assert clean == "You're all set for Saturday."


def test_a_fused_check_in_is_left_alone():
    """No sentence boundary to cut at — slicing mid-clause would produce
    "We're open Monday to Friday, 8am to 6pm -" and look broken."""
    reply = "We're open Monday to Friday - is there anything else I can help you with?"
    clean, _, _ = VA.split_end_signal(reply, already_asked=False)
    assert clean == reply
