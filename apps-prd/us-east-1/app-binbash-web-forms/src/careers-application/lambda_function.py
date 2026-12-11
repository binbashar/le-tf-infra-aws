"""Careers application form handler.

Receives the JSON the binbash.co careers form posts, validates it, and emails it
to the hiring inbox through SES. Contract:
bb-sales-tools/docs/superpowers/specs/2026-09-08-careers-application-form-design.md §4

parse_body, validate and render are pure — no boto3, no environment — so the whole
validation and escaping surface is testable with no AWS credentials. send,
send_rich and deliver are the only parts that touch AWS: deliver tries the branded
email through SES v2 (send_rich) and falls back to the logo-free one through SES v1
(send), so the logo can never cost an application.
"""

import base64
import html as html_module
import json
import logging
import os
from urllib.parse import quote

import boto3
from botocore.config import Config

MAX_BODY_BYTES = 32 * 1024


class TooLarge(Exception):
    """Raw request body exceeded MAX_BODY_BYTES."""


class BadJson(Exception):
    """Body was absent, not valid JSON, or not a JSON object."""


def parse_body(event):
    """Return the request body as a dict.

    API Gateway hands the body through base64 when it decides the content is
    binary, which it can do on a payload we consider text, so both shapes are
    handled rather than assumed.
    """
    raw = event.get("body")
    if raw is None:
        raise BadJson("no body")

    if len(raw) > MAX_BODY_BYTES:
        raise TooLarge(f"body over {MAX_BODY_BYTES} bytes")

    if event.get("isBase64Encoded"):
        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise BadJson("undecodable base64 body") from exc

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BadJson("malformed JSON") from exc

    # A list or a bare string parses fine and then fails inside validate() with an
    # AttributeError — a 500 for what is squarely a client error. Reject here.
    if not isinstance(payload, dict):
        raise BadJson("body is not a JSON object")

    return payload


# Slug -> display name. The slugs are the /people/careers/<slug> routes plus a
# general application; they are also what reaches the email subject, which is why
# this is an allow-list and not a free-text field.
#
# THIS IS ONE HALF OF A CROSS-REPO PAIR. The other half is ROLE_SLUGS in
# apps/binbash-web/lib/content/people/careers-form.ts (bb-ai-sales-tools), which
# renders the <select>. validate() checks the posted role against this dict with no
# fallback, so a slug the form offers and this dict lacks is a 400 on submit, in
# production, with the applicant's message lost. Add here FIRST, then there.
#
# No count is written above on purpose: that sentence said "the six" and the
# 2026-09-13 territory split made it wrong.
#
# "partner-account-manager" is RETIRED as a route -- binbash-web split it into the
# two territory slugs below (PRD F-CAREERS-17 / F-JOBS-13 / F-JOBS-15) and no longer
# offers it. The key stays here anyway: a browser holding a cached copy of the old
# page still posts it, and dropping the key would reject that applicant rather than
# mail their application. It is the one key with no posting behind it, which is why
# its display name says so -- the label reaches the email subject, and "Account
# Manager" alone would not tell the reader which territory to reply about.
#
# The territory labels say "Account Manager", not "Partner Account Manager": the site
# retitled both cards on 2026-09-14 (bb-ai-sales-tools PRD F-CAREERS-18) and the
# email kept the old title until 2026-12-11. The slugs keep "partner-" on purpose --
# renaming a slug is a cross-repo change (see careers-form.ts), a label is not.
ROLES = {
    "presales-solutions-architect": "Presales Solutions Architect",
    "tech-delivery-manager": "Tech Delivery Manager",
    "aws-cloud-engineer": "AWS Cloud Engineer",
    "ai-ml-engineer": "AI/ML Engineer",
    "data-engineer": "Data Engineer",
    "dba-engineer": "DBA Engineer",
    "partner-account-manager-latam": "Account Manager (LATAM)",
    "partner-account-manager-namer": "Account Manager (US & Canada)",
    "partner-account-manager": "Account Manager (territory unstated - cached form)",
    "general": "General application",
}

EXPERIENCE = frozenset({"0-2", "3-5", "6-9", "10+"})
SENIORITY = frozenset({"junior", "semi-senior", "senior", "lead"})
LOCALES = frozenset({"en", "es", "pt"})

# "Have you worked at another AWS Partner?" -- and, after a "yes", which one(s) in
# `awsPartnerName`. bb-ai-sales-tools PRD F-CAREERS-19 / F-JOBS-18.
AWS_PARTNER = frozenset({"yes", "no"})

MAX_LENGTHS = {
    "name": 120,
    "email": 254,
    "country": 80,
    "linkedin": 500,
    "github": 500,
    "awsCerts": 500,
    "awsPartnerName": 200,
    "message": 4000,
}

_REQUIRED_TEXT = ("name", "email", "country", "linkedin")
_URL_FIELDS = ("linkedin", "github", "awsCerts")

# C0 controls (0x00-0x1F) plus DEL (0x7F), removed rather than merely trimmed off
# the ends: a literal CR/LF in `name` would otherwise ride straight into the
# Subject header (`[careers] {role} — {name}`), and SES's structured SendEmail
# call is not proven to sanitise that on its own.
#
# `message` is the one exception (see keep_newlines below): it's a textarea,
# where a line break is meaningful content rather than a header-injection
# vector, so a second table removes every control character EXCEPT LF (0x0A).
# CR (0x0D) is still removed either way, so a Windows-style \r\n collapses to a
# single \n instead of becoming a doubled break.
_STRIP_ALL_CONTROL = str.maketrans("", "", "".join(chr(c) for c in list(range(0x20)) + [0x7F]))
_STRIP_CONTROL_KEEP_LF = str.maketrans(
    "", "", "".join(chr(c) for c in list(range(0x20)) if c != 0x0A) + chr(0x7F)
)


def _text(payload, field, keep_newlines=False):
    """The field as a trimmed string with control characters removed, or '' for
    anything that is not a string.

    keep_newlines=True preserves internal `\\n` (but not `\\r`) and is passed only
    for `message` — every other field, `name` in particular, keeps the strict
    default so nothing can smuggle a line break into the Subject header.
    """
    value = payload.get(field)
    if not isinstance(value, str):
        return ""
    table = _STRIP_CONTROL_KEEP_LF if keep_newlines else _STRIP_ALL_CONTROL
    return value.translate(table).strip()


def _in_closed_set(value, allowed):
    """Membership check that treats an unhashable value (a list or dict sent
    where a string was expected) as simply "not a member" instead of raising.

    `value in allowed` — allowed being a dict or frozenset — hashes value first.
    A client posting `{"role": []}` would otherwise raise TypeError here. That
    would still be caught by lambda_handler's outer try/except Exception (see
    its docstring), so it would not escape as an unhandled Lambda error — but it
    would surface as this module's generic 500 {"ok": false, "error": "server"}
    instead of the more useful §4 contract of a 400 naming the offending field.
    """
    return isinstance(value, str) and value in allowed


# Named `referralSource`, not `company`: on the actual form this hidden field
# sits in a section that also collects a person's name and address, and Chrome
# (plus 1Password and LastPass) autofills anything that looks like an
# organization field — name="company", id="careers-company", label "Company" —
# regardless of autocomplete="off". This function cannot tell a real applicant
# whose browser autofilled the honeypot from a bot that fills every field, so a
# name that triggers autofill silently loses real applications (a 200 with
# nothing sent, and no signal to anyone that it happened). `referralSource`
# carries no such autofill signal — do not rename it back to something more
# natural-sounding.
def is_honeypot_filled(payload):
    """True when the hidden `referralSource` field carries content.

    A human never sees this field. A bot that fills every input does. The caller
    answers 200 anyway — see lambda_handler.
    """
    return bool(_text(payload, "referralSource"))


def _email_looks_valid(value):
    """One @, something on each side of it, no whitespace.

    Deliberately not a full RFC 5322 parse: the only thing riding on this is
    whether Reply-To will work, and a stricter regex rejects valid addresses far
    more often than it catches invalid ones.
    """
    if value.count("@") != 1:
        return False
    local, _, domain = value.partition("@")
    if not local or not domain or "." not in domain:
        return False
    return not any(c.isspace() for c in value)


def validate(payload):
    """Return the names of every failing field. Empty list means valid.

    Every field is checked; the function does not bail on the first failure,
    because the client renders one message per field.
    """
    failed = []

    for field in _REQUIRED_TEXT:
        value = _text(payload, field)
        if not value or len(value) > MAX_LENGTHS[field]:
            failed.append(field)

    if "email" not in failed and not _email_looks_valid(_text(payload, "email")):
        failed.append("email")

    for field in _URL_FIELDS:
        value = _text(payload, field)
        if not value:
            continue  # required-ness for linkedin is already covered above
        if not value.startswith("https://") or len(value) > MAX_LENGTHS[field]:
            if field not in failed:
                failed.append(field)

    if not _in_closed_set(payload.get("role"), ROLES):
        failed.append("role")
    if not _in_closed_set(payload.get("experience"), EXPERIENCE):
        failed.append("experience")
    if not _in_closed_set(payload.get("seniority"), SENIORITY):
        failed.append("seniority")
    if not _in_closed_set(payload.get("locale"), LOCALES):
        failed.append("locale")

    # Required on the form, optional HERE, on purpose: the form that predates this
    # question is live until bb-ai-sales-tools ships its half, and a browser holding a
    # cached copy keeps posting without it after that. Rejecting a missing answer
    # would 400 those applicants and lose their message; render() prints "—" instead.
    # A value that IS sent must still be one of the two the form offers.
    aws_partner = payload.get("awsPartner")
    if aws_partner is not None and not _in_closed_set(aws_partner, AWS_PARTNER):
        failed.append("awsPartner")
    if aws_partner == "yes":
        partner_name = _text(payload, "awsPartnerName")
        if not partner_name or len(partner_name) > MAX_LENGTHS["awsPartnerName"]:
            failed.append("awsPartnerName")

    # `is True`, not truthy: the string "true" and the integer 1 are both a client
    # bug, and a consent checkbox that accepts a coerced value is not consent.
    if payload.get("consent") is not True:
        failed.append("consent")

    message = _text(payload, "message", keep_newlines=True)
    if len(message) > MAX_LENGTHS["message"]:
        failed.append("message")

    return failed


# Order matters: this is the order a recruiter reads them in.
# The email's DETAILS table, top to bottom. Name, country, experience and seniority
# are not rows of their own: the headline and the summary chips above show them.
_DETAIL_ROWS = (
    ("email", "Email"),
    ("linkedin", "LinkedIn"),
    ("github", "GitHub / portfolio"),
    ("awsCerts", "AWS certifications"),
    ("awsPartner", "Previous AWS Partner"),
)


def _aws_partner_value(payload):
    """The "Previous AWS Partner" cell: "Yes — <name>", "No", or "" -- which the
    row loop renders as "—" -- for an application from a form that predates the
    question. The name is dropped after a "no": validate() does not check it then,
    so it must not reach the email either."""
    answer = payload.get("awsPartner")
    if answer == "yes":
        return f"Yes — {_text(payload, 'awsPartnerName')}"
    if answer == "no":
        return "No"
    return ""


# The form's own English labels (bb-ai-sales-tools careers-form.ts experienceOptions
# and seniorityOptions), so a chip reads exactly what the candidate picked. Looked up
# with .get(value, value): a value validate() accepts but these maps lack prints raw
# rather than raising, which would turn a missing label into a lost application.
EXPERIENCE_LABELS = {
    "0-2": "0–2 years",
    "3-5": "3–5 years",
    "6-9": "6–9 years",
    "10+": "10+ years",
}
SENIORITY_LABELS = {
    "junior": "Junior",
    "semi-senior": "Semi-senior",
    "senior": "Senior",
    "lead": "Lead / Staff",
}


# The logo travels inside the email as an inline (cid:) attachment rather than as a
# link: Gmail renders no SVG and strips data: URIs, and a hosted image stays blank
# wherever remote images are blocked. binbash-logo.png is the site's nav wordmark
# (bb-ai-sales-tools apps/binbash-web/public/images/binbash/binbash-nav-icon.svg)
# rasterised onto the header's ink at twice LOGO_WIDTH x LOGO_HEIGHT, so it stays
# sharp on a retina screen. README.md has the command that regenerates it.
LOGO_CID = "binbash-logo"
LOGO_WIDTH = 122
LOGO_HEIGHT = 24
LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "binbash-logo.png")


# Brand colours (bb-ai-sales-tools tailwind.preset.ts: bb-bg, bb-accent, bb-text,
# bb-gray) and the light body's neutrals, as in the approved mockup.
_INK = "#181917"
_LIME = "#D5EE1C"
_OFF_WHITE = "#F5F5F5"
_DASH_GREY = "#9A9A8E"
_MUTED = "#6B6B60"
_SOFT = "#55574F"
_CHIP_BG = "#EFEFEA"
_QUOTE_BG = "#F6F6F2"
_FOOTER_BG = "#F4F4F1"
_PAGE_BG = "#F2F2F0"
# A system stack: Gmail loads no web fonts (spec §3).
_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"

# The first sentence is the old body's wording, kept for any Gmail filter that
# matches it. Reply-To is the candidate (send() sets it), which the second promises.
_FOOTER_TEXT = (
    "Application received from binbash.co. Hitting Reply writes straight to the candidate."
)

_CAREERS_URL = "https://www.binbash.co/people/careers/"
# Slugs with no posting page of their own: the general application, and the retired
# territory-less Account Manager slug that only a cached form still posts.
_NO_POSTING = frozenset({"general", "partner-account-manager"})


def _posting_url(slug):
    """The role's page on binbash.co, or the careers page for a slug with none."""
    if slug in _NO_POSTING:
        return _CAREERS_URL
    return f"{_CAREERS_URL}{slug}/"


def _initials(name):
    """The avatar's letters: the first character of each of the first two
    whitespace-separated words, uppercased. A one-word name gives one letter."""
    return "".join(word[0] for word in name.split()[:2]).upper()


def _mailto(address, subject=None):
    """A mailto: URL to `address`, with `subject` pre-filled when given.

    Both parts are percent-encoded. validate() accepts an address such as
    "ada@example.com?body=hi" (one @, a dot in the domain, no whitespace); left
    raw, its "?" would start a query and write into the recruiter's draft. A role
    label's "&" would likewise cut the subject short. The result is a URL, not
    markup: render() still html-escapes it like every other value.
    """
    url = "mailto:" + quote(address, safe="@")
    if subject:
        url += "?subject=" + quote(subject)
    return url


def render(payload, logo_cid=None):
    """Build (subject, html_body, text_body) from a validated payload.

    The HTML is the branded layout of bb-ai-sales-tools spec 2026-12-11 §5.2, top
    to bottom: the header band, who applied for what, the summary chips, the
    buttons, the message, the details, the footer. With logo_cid the header shows
    the logo as <img src="cid:{logo_cid}"> -- the caller attaches the PNG under
    that Content-ID. Without it the header spells "binbash" in styled text and the
    body holds no <img> and no "cid:" at all, so a send that cannot carry the
    attachment never shows a broken-image box. text_body is the same either way.

    THE ONLY PLACE ESCAPING HAPPENS. Every value below goes through
    html.escape(quote=True) once, where it is interpolated -- quote=True because a
    bare `"` in a name is enough to break out of an attribute, and several values
    sit inside href="..." here: the LinkedIn and posting buttons, the details
    links, and the two mailto: links. This app's own monorepo shipped exactly this
    bug once (AI Use Case Lab SES notification, fixed in PR #173), which is why
    every free-text field has its own escaping test (name, email, country,
    linkedin, github, awsCerts, awsPartnerName, message), each run against both
    variants, and each URL field has a test that a quote in it cannot leave its
    href. The closed-set fields -- role, experience, seniority, locale, awsPartner
    -- are excluded from that set of tests because validate() constrains them to a
    fixed handful of safe literals before render() ever runs; they still pass
    through html.escape() here, just without a dedicated adversarial test.

    The subject is a header, not markup, so it carries the raw value: escaping it
    would put `&lt;` in a recruiter's inbox.
    """

    def e(value):
        return html_module.escape(value, quote=True)

    role = payload["role"]
    role_label = ROLES[role]
    name = _text(payload, "name")
    subject = f"[careers] {role_label} — {name}"

    email = _text(payload, "email")
    linkedin = _text(payload, "linkedin")
    locale = payload["locale"].upper()
    posting = _posting_url(role)
    first_name = (name.split() or [""])[0]
    reply_subject = f"Your application to binbash — {role_label}"
    # message is the one field _text() lets keep internal newlines -- escape first,
    # then turn each surviving \n into a <br> so a multi-paragraph message does not
    # fuse into one line in the HTML. The text body needs no conversion.
    message = _text(payload, "message", keep_newlines=True)

    chips = [
        SENIORITY_LABELS.get(payload["seniority"], payload["seniority"]),
        EXPERIENCE_LABELS.get(payload["experience"], payload["experience"]),
        _text(payload, "country"),
    ]
    # Only after a "yes": validate() does not check the name after a "no", so it
    # must not reach either body then.
    partner_chip = ""
    if payload.get("awsPartner") == "yes":
        partner_chip = f"Ex-AWS Partner · {_text(payload, 'awsPartnerName')}"

    details = {key: _text(payload, key) for key, _ in _DETAIL_ROWS}
    details["awsPartner"] = _aws_partner_value(payload)

    text_body = "\n".join(
        [
            f"{name} applied for {role_label} · binbash.co ({locale})",
            " · ".join(chips + ([partner_chip] if partner_chip else [])),
            "",
            f"Reply: hit Reply, it goes to {email}",
            f"LinkedIn: {linkedin}",
            f"Posting: {posting}",
            "",
            "In their words:",
            message or "No message.",
            "",
            *(f"{label}: {details[key] or '—'}" for key, label in _DETAIL_ROWS),
            "",
            _FOOTER_TEXT,
        ]
    )

    # --- HTML: tables and inline styles only, per the spec's email constraints (§3).
    if logo_cid:
        brand = (
            f'<img src="cid:{e(logo_cid)}" width="{LOGO_WIDTH}" height="{LOGO_HEIGHT}" '
            f'alt="binbash" style="display:block;border:0;width:{LOGO_WIDTH}px;'
            f"height:{LOGO_HEIGHT}px;color:{_OFF_WHITE};font-size:20px;font-weight:800;"
            f'line-height:{LOGO_HEIGHT}px;">'
        )
    else:
        brand = (
            f'<span style="color:{_OFF_WHITE};font-size:20px;font-weight:800;'
            f'line-height:{LOGO_HEIGHT}px;">binbash</span>'
        )

    def chip(label, background, weight):
        return (
            '<span style="display:inline-block;margin:0 6px 6px 0;padding:5px 11px;'
            f"border-radius:999px;background:{background};color:{_INK};font-size:13px;"
            f'font-weight:{weight};line-height:1.3;">{e(label)}</span>'
        )

    chips_html = "".join(chip(label, _CHIP_BG, 600) for label in chips)
    if partner_chip:
        chips_html += chip(partner_chip, _LIME, 700)

    # "Bulletproof" buttons: the fill sits on a table cell, so a client that ignores
    # padding on links still shows a button. Each one is inline-block so the row
    # wraps on a phone instead of widening the card.
    def button(href, label, primary):
        if primary:
            cell, padding, weight = f"background:{_LIME};", "11px 18px", 700
        else:
            cell, padding, weight = f"background:#FFFFFF;border:1px solid {_INK};", "10px 16px", 600
        return (
            '<div style="display:inline-block;margin:0 8px 8px 0;vertical-align:top;">'
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td style="{cell}border-radius:8px;">'
            f'<a href="{e(href)}" style="display:inline-block;padding:{padding};'
            f"font-family:{_FONT};font-size:14px;font-weight:{weight};line-height:1.2;"
            f'color:{_INK};text-decoration:none;border-radius:8px;">{e(label)}</a>'
            "</td></tr></table></div>"
        )

    buttons_html = (
        button(_mailto(email, reply_subject), f"Reply to {first_name}", primary=True)
        + button(linkedin, "LinkedIn", primary=False)
        + button(posting, "View posting", primary=False)
    )

    if message:
        message_html = e(message).replace("\n", "<br>")
    else:
        message_html = f'<span style="color:{_MUTED};">No message.</span>'

    def link(href, label):
        return (
            f'<a href="{e(href)}" style="color:{_INK};text-decoration:underline;">'
            f"{e(label)}</a>"
        )

    def detail(key):
        value = details[key]
        if not value:
            return f'<span style="color:{_DASH_GREY};">—</span>'
        if key == "email":
            return link(_mailto(value), value)
        if key in _URL_FIELDS:
            return link(value, value)
        return e(value)

    rows = []
    for index, (key, label) in enumerate(_DETAIL_ROWS):
        rule = "" if index == len(_DETAIL_ROWS) - 1 else f"border-bottom:1px solid {_CHIP_BG};"
        rows.append(
            "<tr>"
            f'<td style="width:42%;padding:7px 16px 7px 0;vertical-align:top;'
            f'color:{_MUTED};{rule}">{e(label)}</td>'
            '<td style="padding:7px 0;vertical-align:top;word-break:break-word;'
            f'overflow-wrap:anywhere;{rule}">{detail(key)}</td>'
            "</tr>"
        )

    def section(title):
        return (
            '<div style="margin-top:26px;font-size:11px;font-weight:700;'
            f'letter-spacing:.1em;color:{_MUTED};">{e(title)}</div>'
        )

    html_body = "".join(
        [
            "<!DOCTYPE html>",
            '<html lang="en"><head>',
            '<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            '<meta name="color-scheme" content="light">',
            '<meta name="supported-color-schemes" content="light">',
            "</head>",
            f'<body style="margin:0;padding:0;background:{_PAGE_BG};">',
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'border="0" style="background:{_PAGE_BG};">',
            '<tr><td align="center" style="padding:24px 12px;">',
            '<table role="presentation" width="600" cellpadding="0" cellspacing="0" '
            'border="0" style="width:100%;max-width:600px;background:#FFFFFF;'
            f'border-radius:10px;font-family:{_FONT};color:{_INK};">',
            # 1. The header band and the lime rule under it.
            f'<tr><td style="background:{_INK};padding:18px 28px;border-radius:10px 10px 0 0;">',
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'border="0"><tr>',
            f'<td align="left" valign="middle">{brand}</td>',
            '<td align="right" valign="middle" style="font-size:11px;font-weight:700;'
            f'letter-spacing:.12em;color:{_LIME};">NEW APPLICATION</td>',
            "</tr></table></td></tr>",
            '<tr><td style="height:4px;line-height:4px;font-size:4px;'
            f'background:{_LIME};">&nbsp;</td></tr>',
            '<tr><td style="padding:26px 28px 22px;">',
            # 2. Who, and what for. The avatar is its own table so a name that wraps
            # to two lines cannot stretch the circle into an oval.
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'border="0"><tr>',
            '<td width="46" valign="middle" style="width:46px;">',
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>',
            '<td width="46" height="46" align="center" valign="middle" '
            'style="width:46px;height:46px;border-radius:50%;'
            f"background:{_LIME};color:{_INK};font-size:17px;font-weight:800;"
            f'line-height:46px;text-align:center;">{e(_initials(name))}</td>',
            "</tr></table></td>",
            '<td valign="middle" style="padding-left:14px;">',
            '<div style="font-size:22px;font-weight:800;line-height:1.2;'
            f'word-break:break-word;overflow-wrap:anywhere;">{e(name)}</div>',
            f'<div style="margin-top:2px;font-size:14px;line-height:1.4;color:{_SOFT};">'
            f"applied for <b>{e(role_label)}</b> · binbash.co ({e(locale)})</div>",
            "</td></tr></table>",
            # 3. The summary chips.
            f'<div style="margin-top:18px;">{chips_html}</div>',
            # 4. The buttons.
            f'<div style="margin-top:14px;">{buttons_html}</div>',
            # 5. In their words.
            section("IN THEIR WORDS"),
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'border="0" style="margin-top:8px;table-layout:fixed;"><tr>',
            f'<td style="background:{_QUOTE_BG};border-left:4px solid {_LIME};'
            "border-radius:4px;padding:14px 16px;font-size:14px;line-height:1.55;"
            f'word-break:break-word;overflow-wrap:anywhere;">{message_html}</td>',
            "</tr></table>",
            # 6. The details.
            section("DETAILS"),
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'border="0" style="margin-top:6px;border-collapse:collapse;font-size:14px;'
            f'table-layout:fixed;">{"".join(rows)}</table>',
            "</td></tr>",
            # 7. The footer.
            f'<tr><td style="background:{_FOOTER_BG};padding:14px 28px;font-size:12px;'
            f'line-height:1.5;color:{_MUTED};border-radius:0 0 10px 10px;">'
            f"{e(_FOOTER_TEXT)}</td></tr>",
            "</table>",
            "</td></tr></table>",
            "</body></html>",
        ]
    )

    return subject, html_body, text_body


_LOG_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def _log_level():
    """LOG_LEVEL from the environment, validated against a fixed table.

    A malformed value (or logging.getLogger().setLevel's own behaviour of
    raising ValueError on one) must not crash a cold start; it falls back to
    INFO instead.
    """
    return _LOG_LEVELS.get(os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO)


# getLogger(__name__), not getLogger() — the latter is the ROOT logger, so
# LOG_LEVEL=DEBUG would also pull botocore's own request logging into CloudWatch.
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(_log_level())


def _load_logo(path=LOGO_PATH):
    """The logo's bytes, or None when the file cannot be read.

    None is not an error: it sends every application through the logo-free email
    instead. A missing logo must never cost an application, so this warns and
    carries on rather than failing the cold start.
    """
    try:
        with open(path, "rb") as logo:
            return logo.read()
    except OSError:
        LOGGER.warning("logo unreadable at %s; sending without it", path)
        return None


# Read once per cold start, after LOGGER exists so the warning above has somewhere to go.
_LOGO = _load_logo()

# What deliver() logs when the branded email fails and the logo-free one goes out
# instead. It must contain neither phrase monitoring.tf's lost-application alarm
# matches ("SES send failed", "unhandled error in lambda_handler"): a fallback is an
# application that WAS delivered, and must not page anyone. A test reads
# monitoring.tf to hold the two files together.
FALLBACK_MESSAGE = "branded email failed; falling back to the logo-free email"

_ses = None
_sesv2 = None

# The branded attempt is time-boxed: the function has 10 s in all (lambda.tf), and a
# hung SES v2 call under botocore's defaults (60 s timeouts, retries) would spend
# the time the logo-free send needs. One attempt: at most 1 s to connect, 3 s to read.
# total_max_attempts, not max_attempts: botocore's max_attempts counts RETRIES, so
# {"max_attempts": 1} is two attempts -- about 9 s against a hung endpoint.
_SESV2_CONFIG = Config(
    connect_timeout=1,
    read_timeout=3,
    retries={"mode": "standard", "total_max_attempts": 1},
)


def _client():
    """Lazily built so importing this module needs no credentials — which is what
    lets the test suite run anywhere."""
    global _ses
    if _ses is None:
        _ses = boto3.client("ses")
    return _ses


def send(subject, html_body, text_body, reply_to):
    """One SES SendEmail. Raises whatever boto3 raises; the handler maps it."""
    _client().send_email(
        Source=os.environ["SES_FROM_EMAIL"],
        Destination={"ToAddresses": [os.environ["CAREERS_RECIPIENT"]]},
        ReplyToAddresses=[reply_to],
        Message={
            "Subject": {"Data": subject, "Charset": "UTF-8"},
            "Body": {
                "Html": {"Data": html_body, "Charset": "UTF-8"},
                "Text": {"Data": text_body, "Charset": "UTF-8"},
            },
        },
    )


def _response(status, payload):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }



def _client_v2():
    """The SES v2 client for the branded email, built lazily like _client()."""
    global _sesv2
    if _sesv2 is None:
        _sesv2 = boto3.client("sesv2", config=_SESV2_CONFIG)
    return _sesv2


def send_rich(subject, html_body, text_body, reply_to, logo):
    """One SES v2 SendEmail with the logo attached inline under LOGO_CID, the
    Content-ID that render(payload, logo_cid=LOGO_CID) points its <img> at.
    Raises whatever boto3 raises; deliver() decides what that means."""
    _client_v2().send_email(
        FromEmailAddress=os.environ["SES_FROM_EMAIL"],
        Destination={"ToAddresses": [os.environ["CAREERS_RECIPIENT"]]},
        ReplyToAddresses=[reply_to],
        Content={
            "Simple": {
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Html": {"Data": html_body, "Charset": "UTF-8"},
                    "Text": {"Data": text_body, "Charset": "UTF-8"},
                },
                "Attachments": [
                    {
                        "FileName": "binbash-logo.png",
                        "ContentType": "image/png",
                        "ContentDisposition": "INLINE",
                        "ContentId": LOGO_CID,
                        "ContentTransferEncoding": "BASE64",
                        "RawContent": logo,
                    }
                ],
            }
        },
    )


def deliver(*, subject, rich_html, plain_html, text_body, reply_to, logo):
    """Send one application email and return which one went out: "rich" or "plain".

    A layered defence, so the logo can never cost an application. With the logo
    loaded, the branded email goes through SES v2 (send_rich). If that raises, for
    any reason -- an IAM denial, a runtime SDK that does not know Attachments, a
    throttle, the time box above -- the failure is logged under FALLBACK_MESSAGE and
    the logo-free email goes through SES v1 exactly as before (send). With no logo,
    straight to SES v1. Only an SES v1 failure raises; the handler answers 500.

    A v2 failure after SES accepted the message (a lost response) can send a
    duplicate. A duplicate beats a lost application.
    """
    if logo:
        try:
            send_rich(subject, rich_html, text_body, reply_to, logo)
            return "rich"
        except Exception:
            LOGGER.exception(FALLBACK_MESSAGE)
    send(subject, plain_html, text_body, reply_to)
    return "plain"


def lambda_handler(event, _context):
    """Validate, then send. See the spec's §4 for the response table.

    CORS headers are NOT set here — the HTTP API's own `cors_configuration` adds
    them to every response, including the ones this function returns, and IGNORES
    whatever Access-Control-* headers the integration (this Lambda) sends back —
    its copy is dropped, not merged. Setting them here too would be inert, not a
    duplicated header.

    The whole body runs under one outer try/except Exception. validate() already
    guards every closed-set membership check against unhashable input (see
    _in_closed_set), so this is a backstop rather than a fix for a known bug: it
    exists so that a *future* bug here trades API Gateway's own unhandled-error
    500 (a bare {"message": "Internal Server Error"}) for this module's §4
    contract of {"ok": false, "error": "server"} instead.
    """
    try:
        try:
            payload = parse_body(event)
        except TooLarge:
            return _response(413, {"ok": False, "error": "too_large"})
        except BadJson:
            return _response(400, {"ok": False, "error": "validation", "fields": []})

        # Before validation on purpose: a bot that fills every field would otherwise
        # get a 400 listing what it got wrong.
        if is_honeypot_filled(payload):
            LOGGER.info("honeypot filled; dropping submission")
            return _response(200, {"ok": True})

        failed = validate(payload)
        if failed:
            LOGGER.info("validation failed for fields: %s", ",".join(failed))
            return _response(400, {"ok": False, "error": "validation", "fields": failed})

        subject, rich_html, text_body = render(payload, logo_cid=LOGO_CID)
        _, plain_html, _ = render(payload)

        try:
            path = deliver(
                subject=subject,
                rich_html=rich_html,
                plain_html=plain_html,
                text_body=text_body,
                reply_to=_text(payload, "email"),
                logo=_LOGO,
            )
        except Exception:
            # exception() logs the traceback to CloudWatch; the body says nothing, so
            # an IAM or SES error never reaches a browser. Keep the message exactly:
            # monitoring.tf's lost-application alarm matches it.
            LOGGER.exception("SES send failed")
            return _response(500, {"ok": False, "error": "server"})

        LOGGER.info("application sent for role=%s path=%s", payload["role"], path)
        return _response(200, {"ok": True})
    except Exception:
        LOGGER.exception("unhandled error in lambda_handler")
        return _response(500, {"ok": False, "error": "server"})
