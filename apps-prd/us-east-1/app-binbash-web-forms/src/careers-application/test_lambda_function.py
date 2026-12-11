import base64
import json
import logging
import struct
from pathlib import Path

import pytest

from lambda_function import BadJson, TooLarge, parse_body


def test_parses_a_plain_json_body():
    event = {"body": json.dumps({"name": "Ada"}), "isBase64Encoded": False}
    assert parse_body(event) == {"name": "Ada"}


def test_parses_a_base64_encoded_body():
    raw = base64.b64encode(json.dumps({"name": "Ada"}).encode()).decode()
    event = {"body": raw, "isBase64Encoded": True}
    assert parse_body(event) == {"name": "Ada"}


def test_missing_body_is_bad_json():
    with pytest.raises(BadJson):
        parse_body({})


def test_non_object_json_is_bad_json():
    # A bare list would sail through a naive json.loads and then blow up in
    # validate() with an AttributeError, i.e. a 500 for what is a client error.
    with pytest.raises(BadJson):
        parse_body({"body": "[1, 2, 3]", "isBase64Encoded": False})


def test_malformed_json_is_bad_json():
    with pytest.raises(BadJson):
        parse_body({"body": "{not json", "isBase64Encoded": False})


def test_body_over_the_cap_is_too_large():
    event = {"body": "x" * (32 * 1024 + 1), "isBase64Encoded": False}
    with pytest.raises(TooLarge):
        parse_body(event)


from lambda_function import ROLES, is_honeypot_filled, validate


def valid_payload(**overrides):
    """A minimal application that passes validate(). Overrides replace fields;
    passing None for a key deletes it, so 'field is missing' is expressible."""
    payload = {
        "name": "Ada Lovelace",
        "email": "ada@example.com",
        "role": "aws-cloud-engineer",
        "country": "Argentina",
        "linkedin": "https://www.linkedin.com/in/ada",
        "experience": "6-9",
        "seniority": "senior",
        "consent": True,
        "locale": "en",
    }
    for key, value in overrides.items():
        if value is None:
            payload.pop(key, None)
        else:
            payload[key] = value
    return payload


def test_a_complete_application_is_valid():
    assert validate(valid_payload()) == []


def test_optional_fields_may_be_absent():
    assert validate(valid_payload(github=None, awsCerts=None, message=None)) == []


def test_optional_fields_are_accepted_when_present():
    payload = valid_payload(
        github="https://github.com/ada",
        awsCerts="https://skillsprofile.skillbuilder.aws/user/ada/certification-badges",
        message="I would like to work on platform engineering.",
    )
    assert validate(payload) == []


@pytest.mark.parametrize(
    "field", ["name", "email", "role", "country", "linkedin", "experience", "seniority", "locale"]
)
def test_every_required_field_is_required(field):
    assert validate(valid_payload(**{field: None})) == [field]


def test_whitespace_only_is_not_a_value():
    assert validate(valid_payload(name="   ")) == ["name"]


@pytest.mark.parametrize("bad", ["ada", "ada@", "@example.com", "a@b@c.com", "ada example.com"])
def test_malformed_emails_are_rejected(bad):
    assert validate(valid_payload(email=bad)) == ["email"]


@pytest.mark.parametrize("slug", list(ROLES))
def test_every_allow_listed_role_is_accepted(slug):
    assert validate(valid_payload(role=slug)) == []


def test_a_role_outside_the_allow_list_is_rejected():
    # The role is the only field that reaches the subject line, so it is an
    # allow-list rather than a free-text passthrough.
    assert validate(valid_payload(role="ceo")) == ["role"]


# Written out as literals, NOT derived from ROLES. The test above parametrizes over
# list(ROLES), so it asserts that whatever this dict contains is accepted -- it cannot
# fail when a slug is MISSING, which is the only failure mode that matters here.
#
# These are the values apps/binbash-web/lib/content/people/careers-form.ts renders in
# its <select> and locks on each job page. A slug offered there and absent here is a
# 400 on submit with the applicant's message lost, and nothing in either repo holds
# the two sides together automatically -- this list is the pin.
FORM_SLUGS = [
    "presales-solutions-architect",
    "tech-delivery-manager",
    "aws-cloud-engineer",
    "ai-ml-engineer",
    "data-engineer",
    "dba-engineer",
    "partner-account-manager-latam",
    "partner-account-manager-namer",
    "general",
]


@pytest.mark.parametrize("slug", FORM_SLUGS)
def test_every_slug_the_form_offers_is_accepted(slug):
    assert validate(valid_payload(role=slug)) == []


def test_the_retired_partner_account_manager_slug_still_posts():
    # binbash-web split this route into the two territory slugs above on 2026-09-13
    # and stopped offering it. A browser holding a cached copy of the old page still
    # posts it; rejecting that would lose a real application over a stale tab.
    assert validate(valid_payload(role="partner-account-manager")) == []
    assert "territory unstated" in ROLES["partner-account-manager"]


def test_the_territory_roles_carry_the_titles_the_site_shows():
    # binbash-web retitled both territory cards "Account Manager (...)" on 2026-09-14
    # (PRD F-CAREERS-18). These labels reach the email the people team reads, so they
    # must name the opening the candidate actually saw.
    assert ROLES["partner-account-manager-latam"] == "Account Manager (LATAM)"
    assert ROLES["partner-account-manager-namer"] == "Account Manager (US & Canada)"
    assert ROLES["partner-account-manager"] == "Account Manager (territory unstated - cached form)"
    assert not [label for label in ROLES.values() if "Partner Account Manager" in label]


@pytest.mark.parametrize("field", ["linkedin", "github", "awsCerts"])
def test_urls_must_be_https(field):
    assert validate(valid_payload(**{field: "http://example.com"})) == [field]
    assert validate(valid_payload(**{field: "javascript:alert(1)"})) == [field]


def test_consent_must_be_exactly_true():
    assert validate(valid_payload(consent=False)) == ["consent"]
    assert validate(valid_payload(consent="true")) == ["consent"]
    assert validate(valid_payload(consent=1)) == ["consent"]


def test_experience_and_seniority_are_closed_sets():
    assert validate(valid_payload(experience="20+")) == ["experience"]
    assert validate(valid_payload(seniority="principal")) == ["seniority"]


def test_locale_is_a_closed_set():
    assert validate(valid_payload(locale="fr")) == ["locale"]


def test_over_long_values_are_rejected():
    assert validate(valid_payload(name="a" * 121)) == ["name"]
    assert validate(valid_payload(country="a" * 81)) == ["country"]
    assert validate(valid_payload(message="a" * 4001)) == ["message"]
    assert validate(valid_payload(linkedin="https://x.com/" + "a" * 500)) == ["linkedin"]


def test_an_application_without_the_aws_partner_answer_is_still_valid():
    # The form that predates the "worked at another AWS Partner?" question stays live
    # until the bb-ai-sales-tools PR ships, and a browser holding a cached copy keeps
    # posting without it after that. Requiring the answer here would 400 those
    # applicants and lose their message -- the form requires it instead.
    assert validate(valid_payload(awsPartner=None, awsPartnerName=None)) == []


# Literals, for the same reason as FORM_SLUGS above: these are the two values the
# form's <select> sends.
@pytest.mark.parametrize(
    "answer", [{"awsPartner": "no"}, {"awsPartner": "yes", "awsPartnerName": "Acme Cloud"}]
)
def test_both_aws_partner_answers_the_form_sends_are_accepted(answer):
    assert validate(valid_payload(**answer)) == []


def test_the_aws_partner_answer_is_a_closed_set():
    # "" is the form's unselected "—" option: only a client that skipped its own
    # validation can send it, and the field error tells that applicant what to fix.
    assert validate(valid_payload(awsPartner="")) == ["awsPartner"]
    assert validate(valid_payload(awsPartner="maybe")) == ["awsPartner"]
    assert validate(valid_payload(awsPartner=True)) == ["awsPartner"]


def test_a_yes_needs_the_partner_name():
    assert validate(valid_payload(awsPartner="yes")) == ["awsPartnerName"]
    assert validate(valid_payload(awsPartner="yes", awsPartnerName="   ")) == ["awsPartnerName"]


def test_the_partner_name_is_capped_at_200_characters():
    assert validate(valid_payload(awsPartner="yes", awsPartnerName="a" * 200)) == []
    assert validate(valid_payload(awsPartner="yes", awsPartnerName="a" * 201)) == ["awsPartnerName"]


def test_a_no_ignores_a_stray_partner_name():
    # render() never prints the name after a "no", so a client that sends one anyway
    # must not get a 400 over a field the email would drop.
    assert validate(valid_payload(awsPartner="no", awsPartnerName="a" * 201)) == []


def test_every_failing_field_is_reported_not_just_the_first():
    # The client renders a message per field. Bailing on the first failure would
    # make a form with three errors take three round trips to fix.
    assert sorted(validate(valid_payload(email="nope", consent=False))) == ["consent", "email"]


def test_honeypot_empty_or_absent_is_not_filled():
    assert is_honeypot_filled(valid_payload()) is False
    assert is_honeypot_filled(valid_payload(referralSource="")) is False
    assert is_honeypot_filled(valid_payload(referralSource="   ")) is False


def test_honeypot_with_content_is_filled():
    assert is_honeypot_filled(valid_payload(referralSource="Acme Corp")) is True


import lambda_function
from lambda_function import (
    EXPERIENCE,
    EXPERIENCE_LABELS,
    LOGO_CID,
    SENIORITY,
    SENIORITY_LABELS,
    render,
)

XSS = '<script>alert("x")</script>'


def test_subject_names_the_role_and_the_applicant():
    subject, _, _ = render(valid_payload())
    assert subject == "[careers] AWS Cloud Engineer — Ada Lovelace"


def test_general_applications_say_so_in_the_subject():
    subject, _, _ = render(valid_payload(role="general"))
    assert subject == "[careers] General application — Ada Lovelace"


def test_a_dba_application_is_titled_in_the_subject():
    subject, _, _ = render(valid_payload(role="dba-engineer"))
    assert subject == "[careers] DBA Engineer — Ada Lovelace"


def test_html_body_carries_every_submitted_value():
    _, html, _ = render(
        valid_payload(
            github="https://github.com/ada",
            awsCerts="https://skillsprofile.skillbuilder.aws/user/ada/certification-badges",
            message="Platform engineering, please.",
            awsPartner="yes",
            awsPartnerName="Acme Cloud",
        )
    )
    for expected in [
        "Ada Lovelace",
        "ada@example.com",
        "AWS Cloud Engineer",
        "Argentina",
        "https://www.linkedin.com/in/ada",
        "https://github.com/ada",
        "https://skillsprofile.skillbuilder.aws/user/ada/certification-badges",
        "6–9 years",
        "Senior",
        "Platform engineering, please.",
        "Previous AWS Partner",
        "Yes — Acme Cloud",
    ]:
        assert expected in html


def test_text_body_carries_every_submitted_value():
    _, _, text = render(valid_payload(message="Platform engineering, please."))
    for expected in ["Ada Lovelace", "ada@example.com", "AWS Cloud Engineer", "Argentina"]:
        assert expected in text


def test_absent_optional_fields_render_a_dash_not_the_word_none():
    _, html, text = render(valid_payload())
    assert "None" not in html
    assert "None" not in text


# Exact lines, via splitlines(): a bare substring "Previous AWS Partner: No" would
# also match a "No — Acme Cloud" that leaked the name past a "no".
@pytest.mark.parametrize(
    "answer,line",
    [
        (
            {"awsPartner": "yes", "awsPartnerName": "Acme Cloud"},
            "Previous AWS Partner: Yes — Acme Cloud",
        ),
        ({"awsPartner": "no"}, "Previous AWS Partner: No"),
        ({}, "Previous AWS Partner: —"),  # posted by a form that predates the question
    ],
)
def test_the_aws_partner_line_in_the_text_body(answer, line):
    _, _, text = render(valid_payload(**answer))
    assert line in text.splitlines()


def test_a_no_drops_a_stray_partner_name_from_both_bodies():
    _, html, text = render(valid_payload(awsPartner="no", awsPartnerName="Acme Cloud"))
    assert "Acme Cloud" not in html
    assert "Acme Cloud" not in text


@pytest.mark.parametrize("logo_cid", [None, LOGO_CID])
@pytest.mark.parametrize(
    "field", ["name", "email", "country", "linkedin", "github", "awsCerts", "message"]
)
def test_script_tags_are_escaped_in_the_html_body(field, logo_cid):
    # Every free-text field goes through this test — the closed-set fields (role,
    # experience, seniority, locale) are excluded because validate() constrains
    # them to a fixed set of safe literals before render() ever sees them, so they
    # cannot carry arbitrary markup in the first place. linkedin/github/awsCerts
    # matter here precisely because the URL check (https:// prefix + length cap)
    # does not forbid a payload like https://x.com/"><script>alert(1)</script>.
    # Both variants: the logo and logo-free bodies are separate sends, and either
    # can be the one a recruiter opens.
    _, html, _ = render(valid_payload(**{field: XSS}), logo_cid=logo_cid)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


@pytest.mark.parametrize("logo_cid", [None, LOGO_CID])
def test_the_partner_name_is_escaped_in_the_html_body(logo_cid):
    # Not in the parametrize above: the name is only printed after a "yes", so it
    # needs that answer beside it to reach render's output at all.
    _, html, _ = render(valid_payload(awsPartner="yes", awsPartnerName=XSS), logo_cid=logo_cid)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_the_subject_carries_raw_unescaped_text():
    subject, _, _ = render(valid_payload(name=XSS))
    # The subject is a header, not markup — it must carry the raw, UNescaped text.
    # `"alert" in subject` would pass whether or not the subject was escaped
    # (html.escape leaves the word "alert" untouched), so it cannot catch a
    # regression. Pin the literal angle brackets instead: a future "harden
    # render()" pass that starts escaping the subject would redden this test
    # rather than silently shipping &lt;script&gt; into a recruiter's inbox.
    assert "<script>" in subject


@pytest.mark.parametrize("logo_cid", [None, LOGO_CID])
def test_quotes_are_escaped_so_an_attribute_cannot_be_broken_out_of(logo_cid):
    # The closing quote after "alert(1)" matters: without it, the raw string never
    # contains `onload="alert(1)"` even when nothing is escaped, so the first
    # assertion could never fail. With it, escaping is the only thing standing
    # between this and a literal onload handler landing in the HTML body.
    _, html, _ = render(valid_payload(name='Ada" onload="alert(1)"'), logo_cid=logo_cid)
    assert 'onload="alert(1)"' not in html
    assert "&quot;" in html


def test_control_characters_cannot_inject_into_the_subject():
    # A literal CR/LF in `name` would ride straight into the Subject header
    # (`[careers] {role} — {name}`) if _text() only trimmed the ends. This is the
    # classic web-form header-injection shape ("Bcc: attacker@evil.com" smuggled
    # in on a second line) — SES's structured SendEmail is not proven to sanitise
    # it on its own, so _text() strips control characters rather than relying on
    # that.
    subject, _, _ = render(valid_payload(name="Ada\r\nBcc: attacker@evil.com"))
    assert "\r" not in subject
    assert "\n" not in subject
    assert "Bcc" in subject  # stripped of control chars, not silently dropped


def test_a_multiline_message_renders_with_br_between_lines_in_the_html_body():
    # Round-1's control-character strip was applied inside the shared _text()
    # helper, so it deleted newlines from every field, `message` included — a
    # regression this test would have caught: it fused "...team." and "Before..."
    # with no space or break at all.
    _, html, _ = render(
        valid_payload(message="I led the platform team.\nBefore that, SRE at Acme.")
    )
    assert "I led the platform team.<br>Before that, SRE at Acme." in html


def test_a_multiline_message_keeps_its_line_break_in_the_text_body():
    _, _, text = render(
        valid_payload(message="I led the platform team.\nBefore that, SRE at Acme.")
    )
    assert "I led the platform team.\nBefore that, SRE at Acme." in text


def test_crlf_in_a_message_does_not_produce_a_doubled_break():
    # \r\n must collapse to one line break, not two — a naive "keep \r and \n
    # both" fix would render a blank line between every paragraph.
    _, html, _ = render(valid_payload(message="Line one.\r\nLine two."))
    assert "Line one.<br>Line two." in html
    assert "<br><br>" not in html


# --- The branded layout (bb-ai-sales-tools spec 2026-12-11 §5.2) -----------------
# render() builds two variants from one template: with the logo (an <img> pointing at
# the inline attachment) and without it (styled text, so a send that cannot carry
# the attachment never shows a broken-image box).


def test_the_logo_variant_points_at_the_inline_attachment():
    _, html, _ = render(valid_payload(), logo_cid=LOGO_CID)
    assert f'src="cid:{LOGO_CID}"' in html and 'alt="binbash"' in html


def test_the_logo_free_variant_has_no_image_to_break():
    _, html, _ = render(valid_payload())
    assert "<img" not in html and "cid:" not in html and ">binbash<" in html


@pytest.mark.parametrize("logo_cid", [None, LOGO_CID])
def test_both_variants_open_with_the_banner_and_close_with_the_footer(logo_cid):
    _, html, _ = render(valid_payload(), logo_cid=logo_cid)
    assert "NEW APPLICATION" in html
    # The first sentence is the old body's wording, kept for any Gmail filter on it.
    assert (
        "Application received from binbash.co. Hitting Reply writes straight to the candidate."
        in html
    )


def test_the_text_body_is_the_same_in_both_variants():
    assert render(valid_payload())[2] == render(valid_payload(), logo_cid=LOGO_CID)[2]


def test_the_headline_names_the_role_and_the_locale():
    _, html, _ = render(valid_payload(locale="pt"))
    assert "applied for <b>AWS Cloud Engineer</b> · binbash.co (PT)" in html


@pytest.mark.parametrize(
    "name,initials",
    [
        ("Ada Lovelace", "AL"),
        ("Ada", "A"),
        ("  ada   lovelace  ", "AL"),
        ("ángela maría ríos", "ÁM"),
    ],
)
def test_initials(name, initials):
    assert lambda_function._initials(name) == initials


def test_the_reply_button_greets_the_first_name():
    _, html, _ = render(valid_payload(name="  Ada   Lovelace "))
    assert ">AL<" in html and "Reply to Ada" in html


def test_chips_use_the_forms_own_labels():
    _, html, _ = render(valid_payload(experience="10+", seniority="lead", country="Uruguay"))
    for chip in ("10+ years", "Lead / Staff", "Uruguay"):
        assert chip in html


def test_every_closed_set_value_has_a_chip_label():
    assert set(EXPERIENCE_LABELS) == EXPERIENCE and set(SENIORITY_LABELS) == SENIORITY


def test_an_unlabelled_value_still_renders_instead_of_losing_the_application(monkeypatch):
    # validate() and the label maps are separate lists; a value added to one and not
    # the other must print raw, not raise a KeyError that turns into a lost send.
    monkeypatch.delitem(lambda_function.SENIORITY_LABELS, "senior")
    _, html, _ = render(valid_payload())
    assert ">senior<" in html


def test_the_aws_partner_chip_appears_only_after_a_yes():
    _, html, _ = render(valid_payload(awsPartner="yes", awsPartnerName="Acme Cloud"))
    assert "Ex-AWS Partner · Acme Cloud" in html
    for answer in ({"awsPartner": "no"}, {}):
        assert "Ex-AWS Partner" not in render(valid_payload(**answer))[1]


def test_reply_opens_a_draft_to_the_candidate_with_the_subject_filled_in():
    _, html, _ = render(valid_payload())
    assert (
        'href="mailto:ada@example.com?subject=Your%20application%20to%20binbash'
        '%20%E2%80%94%20AWS%20Cloud%20Engineer"'
    ) in html


def test_the_reply_subject_encodes_an_ampersand_in_the_role():
    # A raw & would end the subject at "US " in the recruiter's draft.
    _, html, _ = render(valid_payload(role="partner-account-manager-namer"))
    assert "Account%20Manager%20%28US%20%26%20Canada%29" in html
    assert "applied for <b>Account Manager (US &amp; Canada)</b>" in html


def test_mailto_syntax_in_an_email_cannot_add_a_header():
    # validate() accepts this address (one @, a dot in the domain, no whitespace).
    # Unencoded, the ? would start a query and pre-fill the recruiter's draft.
    _, html, _ = render(valid_payload(email="ada@example.com?body=hi"))
    assert "mailto:ada@example.com?body=" not in html
    assert "mailto:ada@example.com%3Fbody%3Dhi" in html


@pytest.mark.parametrize(
    "slug,url",
    [
        ("dba-engineer", "https://www.binbash.co/people/careers/dba-engineer/"),
        ("general", "https://www.binbash.co/people/careers/"),
        ("partner-account-manager", "https://www.binbash.co/people/careers/"),
    ],
)
def test_view_posting_links_to_the_role_page(slug, url):
    assert f'href="{url}"' in render(valid_payload(role=slug))[1]


def test_the_message_comes_before_the_details():
    _, html, _ = render(valid_payload(message="Platform engineering, please."))
    assert (
        html.index("IN THEIR WORDS")
        < html.index("Platform engineering, please.")
        < html.index("DETAILS")
    )


def test_an_empty_message_says_so():
    assert "No message." in render(valid_payload())[1]


def test_the_message_block_wraps_long_unbroken_text():
    # Without it a pasted URL or a run of characters widens the 600px card on a phone.
    _, html, _ = render(valid_payload(message="x" * 300))
    assert "word-break:break-word" in html[html.index("IN THEIR WORDS") : html.index("x" * 300)]


def test_details_link_the_email_and_every_url():
    _, html, _ = render(
        valid_payload(github="https://github.com/ada", awsCerts="https://example.com/certs")
    )
    for href in (
        'href="mailto:ada@example.com"',
        'href="https://github.com/ada"',
        'href="https://example.com/certs"',
        'href="https://www.linkedin.com/in/ada"',
    ):
        assert href in html


@pytest.mark.parametrize("logo_cid", [None, LOGO_CID])
@pytest.mark.parametrize("field", ["linkedin", "github", "awsCerts"])
def test_a_url_cannot_break_out_of_its_href(field, logo_cid):
    # The URL check only demands an https:// prefix, so a quote later in the value
    # reaches render(); inside href="..." it is the whole attack.
    payload = valid_payload(**{field: 'https://x.example/" onmouseover="alert(1)"'})
    assert 'onmouseover="alert(1)"' not in render(payload, logo_cid=logo_cid)[1]


def test_the_text_body_reads_top_to_bottom_like_the_html():
    _, _, text = render(valid_payload())
    assert text == (
        "Ada Lovelace applied for AWS Cloud Engineer · binbash.co (EN)\n"
        "Senior · 6–9 years · Argentina\n"
        "\n"
        "Reply: hit Reply, it goes to ada@example.com\n"
        "LinkedIn: https://www.linkedin.com/in/ada\n"
        "Posting: https://www.binbash.co/people/careers/aws-cloud-engineer/\n"
        "\n"
        "In their words:\n"
        "No message.\n"
        "\n"
        "Email: ada@example.com\n"
        "LinkedIn: https://www.linkedin.com/in/ada\n"
        "GitHub / portfolio: —\n"
        "AWS certifications: —\n"
        "Previous AWS Partner: —\n"
        "\n"
        "Application received from binbash.co. Hitting Reply writes straight to the candidate."
    )


def test_the_text_summary_names_a_previous_aws_partner():
    _, _, text = render(valid_payload(awsPartner="yes", awsPartnerName="Acme Cloud"))
    assert "Senior · 6–9 years · Argentina · Ex-AWS Partner · Acme Cloud" in text.splitlines()


from lambda_function import FALLBACK_MESSAGE, deliver

# The real factory, saved before the autouse guard below replaces it in every test:
# the time-box test builds it (with boto3.client stubbed) to read its Config.
_REAL_CLIENT_V2 = lambda_function._client_v2


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SES_FROM_EMAIL", "careers@binbash.co")
    monkeypatch.setenv("CAREERS_RECIPIENT", "people@binbash.com.ar")


@pytest.fixture(autouse=True)
def _no_real_ses(monkeypatch):
    """No test reaches SES, whichever path it exercises. A test that needs a client
    patches _client or _client_v2 itself, which overrides this for that test."""

    def refuse():
        raise AssertionError("a test reached a real SES client")

    monkeypatch.setattr(lambda_function, "_client", refuse)
    monkeypatch.setattr(lambda_function, "_client_v2", refuse)


@pytest.fixture
def sent(monkeypatch):
    """Capture deliver() calls instead of reaching SES. The handler calls deliver()
    with keyword arguments, so each entry is one call's kwargs."""
    calls = []
    monkeypatch.setattr(
        lambda_function, "deliver", lambda **kwargs: calls.append(kwargs) or "rich"
    )
    return calls


def invoke(payload):
    return lambda_function.lambda_handler(
        {"body": json.dumps(payload), "isBase64Encoded": False}, None
    )


def body_of(response):
    return json.loads(response["body"])


def test_a_valid_application_returns_200_and_sends(sent):
    response = invoke(valid_payload())
    assert response["statusCode"] == 200
    assert body_of(response) == {"ok": True}
    assert len(sent) == 1


def test_reply_to_is_the_applicant(sent):
    invoke(valid_payload(email="ada@example.com"))
    assert sent[0]["reply_to"] == "ada@example.com"


def test_send_calls_ses_with_the_right_kwargs(monkeypatch):
    # Every other test in this file patches send() itself out, which means the
    # body of send() would otherwise never run under test — a wrong env-var name,
    # a swapped Html/Text part, or a dropped Charset would still ship a fully
    # green suite. Patch _client() instead, one level lower, so send() executes.
    calls = []

    class FakeSesClient:
        def send_email(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(lambda_function, "_client", lambda: FakeSesClient())

    lambda_function.send("Subject line", "<p>html</p>", "text", "ada@example.com")

    assert len(calls) == 1
    kwargs = calls[0]
    assert kwargs["Source"] == "careers@binbash.co"
    assert kwargs["Destination"] == {"ToAddresses": ["people@binbash.com.ar"]}
    assert kwargs["ReplyToAddresses"] == ["ada@example.com"]
    message = kwargs["Message"]
    assert message["Subject"] == {"Data": "Subject line", "Charset": "UTF-8"}
    assert message["Body"]["Html"] == {"Data": "<p>html</p>", "Charset": "UTF-8"}
    assert message["Body"]["Text"] == {"Data": "text", "Charset": "UTF-8"}


def test_validation_failure_returns_400_and_names_the_fields(sent):
    response = invoke(valid_payload(email="nope", consent=False))
    assert response["statusCode"] == 400
    payload = body_of(response)
    assert payload["ok"] is False
    assert payload["error"] == "validation"
    assert sorted(payload["fields"]) == ["consent", "email"]
    assert sent == []


@pytest.mark.parametrize("field", ["role", "experience", "seniority", "locale", "awsPartner"])
def test_an_unhashable_closed_set_value_returns_400_not_500(field, sent):
    # payload.get(field) not in ROLES/EXPERIENCE/SENIORITY/LOCALES hashes the
    # value; a list is unhashable, so a naive membership check would raise
    # TypeError inside validate(). lambda_handler's outer try/except Exception
    # would still catch that — it would not escape as an unhandled Lambda error
    # — but it would surface as this module's generic 500 {"ok": false, "error":
    # "server"} instead of the §4 contract of a 400 naming the field.
    # _in_closed_set() guards against that here so any anonymous caller sending
    # a two-character body change (e.g. `"role": []`) still gets the useful 400.
    response = invoke(valid_payload(**{field: []}))
    assert response["statusCode"] == 400
    assert body_of(response)["fields"] == [field]
    assert sent == []


def test_a_filled_honeypot_returns_200_and_sends_nothing(sent):
    # A 400 tells a bot which field caught it. A 200 teaches it nothing.
    response = invoke(valid_payload(referralSource="Acme Corp"))
    assert response["statusCode"] == 200
    assert body_of(response) == {"ok": True}
    assert sent == []


def test_a_filled_honeypot_wins_even_when_the_rest_is_invalid(sent):
    response = invoke(valid_payload(referralSource="Acme", email="nope"))
    assert response["statusCode"] == 200
    assert sent == []


def test_an_oversized_body_returns_413(sent):
    response = lambda_function.lambda_handler(
        {"body": "x" * (32 * 1024 + 1), "isBase64Encoded": False}, None
    )
    assert response["statusCode"] == 413
    assert body_of(response)["error"] == "too_large"
    assert sent == []


def test_malformed_json_returns_400(sent):
    response = lambda_function.lambda_handler({"body": "{nope", "isBase64Encoded": False}, None)
    assert response["statusCode"] == 400
    assert sent == []


def test_an_ses_failure_returns_500_with_no_internals_in_the_body(monkeypatch):
    def explode(**_kwargs):
        raise RuntimeError("AccessDenied: ses:SendEmail on arn:aws:ses:...")

    monkeypatch.setattr(lambda_function, "deliver", explode)
    response = invoke(valid_payload())
    assert response["statusCode"] == 500
    assert body_of(response) == {"ok": False, "error": "server"}
    assert "AccessDenied" not in response["body"]


def test_every_response_carries_json_content_type(sent):
    assert invoke(valid_payload())["headers"]["Content-Type"] == "application/json"


def test_an_unhandled_exception_still_returns_the_500_contract(sent, monkeypatch):
    # A backstop, not a substitute for fixing specific bugs: if some future code
    # path raises anywhere between parsing and sending, the handler must still
    # answer with the §4 shape rather than letting API Gateway's own unhandled-
    # error 500 (a bare {"message": "Internal Server Error"}) leak through.
    def explode(_payload):
        raise RuntimeError("boom")

    monkeypatch.setattr(lambda_function, "validate", explode)
    response = invoke(valid_payload())
    assert response["statusCode"] == 500
    assert body_of(response) == {"ok": False, "error": "server"}
    assert sent == []


# --- The two send paths (bb-ai-sales-tools spec 2026-12-11 §5.2) ------------------
# A layered defence, so each layer is tested on its own: a test that only asserts
# "an email was sent" passes no matter which layer sent it.

DELIVERY = dict(
    subject="[careers] DBA Engineer — Ada Lovelace",
    rich_html='<img src="cid:binbash-logo">',
    plain_html="<p>plain</p>",
    text_body="text",
    reply_to="ada@example.com",
    logo=b"PNG",
)


def _record(monkeypatch, name):
    calls = []
    monkeypatch.setattr(lambda_function, name, lambda *args: calls.append(args))
    return calls


def _explode(monkeypatch, name):
    def boom(*_args):
        raise RuntimeError("ParamValidationError: Unknown parameter Attachments")

    monkeypatch.setattr(lambda_function, name, boom)


def test_layer_1_the_rich_path_alone_sends_when_it_works(monkeypatch):
    rich, plain = _record(monkeypatch, "send_rich"), _record(monkeypatch, "send")
    assert deliver(**DELIVERY) == "rich"
    assert plain == []
    assert rich == [
        (
            "[careers] DBA Engineer — Ada Lovelace",
            '<img src="cid:binbash-logo">',
            "text",
            "ada@example.com",
            b"PNG",
        )
    ]


def test_layer_2_a_rich_failure_sends_the_logo_free_html(monkeypatch, caplog):
    _explode(monkeypatch, "send_rich")
    plain = _record(monkeypatch, "send")
    assert deliver(**DELIVERY) == "plain"
    assert plain == [
        ("[careers] DBA Engineer — Ada Lovelace", "<p>plain</p>", "text", "ada@example.com")
    ]
    fallback = [r for r in caplog.records if r.getMessage() == FALLBACK_MESSAGE]
    assert fallback and fallback[0].exc_info


def test_layer_3_both_paths_failing_answers_500_with_the_alarm_phrase(monkeypatch, caplog):
    _explode(monkeypatch, "send_rich")
    _explode(monkeypatch, "send")
    assert invoke(valid_payload())["statusCode"] == 500
    assert "SES send failed" in [r.getMessage() for r in caplog.records]


def test_layer_4_without_a_logo_the_rich_path_is_never_tried(monkeypatch):
    # Recorded, not exploded: an exploding send_rich would fall back to send() and
    # return "plain" anyway, so the test could not tell "never tried" from "tried
    # and failed".
    rich, plain = _record(monkeypatch, "send_rich"), _record(monkeypatch, "send")
    assert deliver(**{**DELIVERY, "logo": None}) == "plain"
    assert rich == []
    assert plain[0][1] == "<p>plain</p>"


import re


def test_the_fallback_cannot_trip_the_lost_application_alarm():
    # monitoring.tf pages Slack on either phrase: a lost application. A fallback is an
    # application that WAS delivered, just without the logo, so its log line must
    # carry neither -- and both must still be in the filter. Its `pattern` line is
    # read, not the whole file: the alarm's description names a phrase too, so a
    # phrase dropped from the filter would still be found elsewhere in the file.
    monitoring_tf = (Path(lambda_function.__file__).parents[2] / "monitoring.tf").read_text()
    pattern = re.search(r'^\s*pattern\s*=\s*"(.*)"\s*$', monitoring_tf, re.M).group(1)
    for phrase in ("SES send failed", "unhandled error in lambda_handler"):
        assert phrase in pattern and phrase not in FALLBACK_MESSAGE


def test_an_unhandled_exception_logs_the_alarm_phrase(sent, monkeypatch, caplog):
    monkeypatch.setattr(lambda_function, "validate", lambda _p: 1 / 0)
    invoke(valid_payload())
    assert "unhandled error in lambda_handler" in [r.getMessage() for r in caplog.records]


def test_the_handler_offers_both_variants_and_the_logo(sent):
    invoke(valid_payload())
    call = sent[0]
    assert f"cid:{LOGO_CID}" in call["rich_html"] and "cid:" not in call["plain_html"]
    assert call["logo"] is lambda_function._LOGO


def test_a_sent_application_logs_which_email_went_out(sent, caplog):
    # The post-apply production check greps this line for path=rich or path=plain.
    caplog.set_level(logging.INFO)
    invoke(valid_payload())
    assert "application sent for role=aws-cloud-engineer path=rich" in [
        r.getMessage() for r in caplog.records
    ]


def test_send_rich_calls_sesv2_with_simple_content_and_an_inline_logo(monkeypatch):
    # The same reason test_send_calls_ses_with_the_right_kwargs exists: every other
    # test replaces send_rich() whole, so its body would otherwise never run.
    calls = []

    class FakeSesV2:
        def send_email(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(lambda_function, "_client_v2", lambda: FakeSesV2())
    lambda_function.send_rich("Subject line", "<p>html</p>", "text", "ada@example.com", b"PNG")
    assert calls == [
        {
            "FromEmailAddress": "careers@binbash.co",
            "Destination": {"ToAddresses": ["people@binbash.com.ar"]},
            "ReplyToAddresses": ["ada@example.com"],
            "Content": {
                "Simple": {
                    "Subject": {"Data": "Subject line", "Charset": "UTF-8"},
                    "Body": {
                        "Html": {"Data": "<p>html</p>", "Charset": "UTF-8"},
                        "Text": {"Data": "text", "Charset": "UTF-8"},
                    },
                    "Attachments": [
                        {
                            "FileName": "binbash-logo.png",
                            "ContentType": "image/png",
                            "ContentDisposition": "INLINE",
                            "ContentId": LOGO_CID,
                            "ContentTransferEncoding": "BASE64",
                            "RawContent": b"PNG",
                        }
                    ],
                }
            },
        }
    ]


def test_the_branded_attempt_is_time_boxed(monkeypatch):
    # The function has 10 s in all (lambda.tf). A hung SES v2 call under botocore's
    # defaults (60 s timeouts, retries) would spend the time the fallback needs.
    built = {}
    monkeypatch.setattr(
        lambda_function.boto3,
        "client",
        lambda name, **kw: built.update(name=name, **kw) or object(),
    )
    monkeypatch.setattr(lambda_function, "_sesv2", None)
    _REAL_CLIENT_V2()
    config = built["config"]
    assert built["name"] == "sesv2"
    assert config is lambda_function._SESV2_CONFIG
    assert config.connect_timeout + config.read_timeout <= 4


import os

import boto3
import botocore.retries.standard
from botocore.exceptions import ReadTimeoutError


def test_the_branded_attempt_is_made_once(monkeypatch):
    # The time box above holds only for ONE attempt. botocore's retries "max_attempts"
    # counts retries, not attempts, so {"max_attempts": 1} meant two: about 9 s against
    # a hung endpoint, leaving the fallback about 1 s of the 10. Reading the config back
    # cannot see that, so count what a real client does with the module's own config,
    # offline: each attempt is stopped before it opens a socket.
    for name in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    # No backoff sleep between attempts, so a regression fails fast instead of slowly.
    monkeypatch.setattr(botocore.retries.standard.ExponentialBackoff, "delay_amount", lambda self, context: 0)
    client = boto3.session.Session().client(
        "sesv2",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        config=lambda_function._SESV2_CONFIG,
    )
    attempts = []

    def hang(request, **_):
        attempts.append(request.url)
        raise ReadTimeoutError(endpoint_url=request.url)

    client.meta.events.register("before-send.sesv2.SendEmail", hang)
    with pytest.raises(ReadTimeoutError):
        client.send_email(
            FromEmailAddress="careers@binbash.co",
            Destination={"ToAddresses": ["people@binbash.co"]},
            Content={"Simple": {"Subject": {"Data": "s"}, "Body": {"Text": {"Data": "t"}}}},
        )
    assert len(attempts) == 1


@pytest.mark.parametrize(
    "value,expected",
    [
        ("DEBUG", logging.DEBUG),
        ("warning", logging.WARNING),
        ("nonsense", logging.INFO),
        (None, logging.INFO),
    ],
)
def test_log_level_falls_back_to_info_for_garbage(monkeypatch, value, expected):
    # logging.getLogger() with no name is the ROOT logger — setting its level from
    # an unvalidated LOG_LEVEL would also gate botocore's own logging, and an
    # unrecognised value must not raise at import time (a cold-start failure).
    if value is None:
        monkeypatch.delenv("LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("LOG_LEVEL", value)
    assert lambda_function._log_level() == expected


def test_logger_is_not_the_root_logger():
    assert lambda_function.LOGGER.name != "root"


from lambda_function import LOGO_HEIGHT, LOGO_WIDTH


def test_the_committed_logo_is_a_png_at_twice_its_display_size():
    # The <img> tag declares LOGO_WIDTH x LOGO_HEIGHT; the file is rasterised at 2x so
    # it stays sharp on a retina screen. A PNG regenerated at any other size would
    # render blurred or stretched, and nothing else here would notice.
    logo = lambda_function._load_logo()
    assert logo[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", logo[16:24]) == (2 * LOGO_WIDTH, 2 * LOGO_HEIGHT)


def test_a_missing_logo_loads_as_none_and_warns(tmp_path, caplog):
    # None is what sends the application through the logo-free path instead of
    # failing it: an unreadable logo must never cost an application.
    assert lambda_function._load_logo(str(tmp_path / "absent.png")) is None
    assert [r for r in caplog.records if r.levelno == logging.WARNING]
