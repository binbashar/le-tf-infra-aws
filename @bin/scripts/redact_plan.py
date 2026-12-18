#!/usr/bin/env python3
"""Redact a `tofu plan` excerpt before pasting it into a PR on this public repo.

Why Python and not `sed`: BSD/macOS `sed -E` silently ignores `\\b`, so the
obvious `sed -E 's/\\b[0-9]{12}\\b/.../'` is a no-op on a Mac and leaves every
account ID in place. BSD wants `[[:<:]]`/`[[:>:]]` and GNU wants `\\b`, so no
single sed expression is portable. `re` behaves the same on both.

Order matters: UUIDs are redacted before bare digit runs, otherwise `\\d{12}`
chews through a UUID's digit groups first and the scan passes on the mangled
result.

IAM Identity Center IDs are redacted too: they are not account IDs, but they
identify this organization's instance (`ssoins-`/`ins-`), identity store (`d-`),
applications (`apl-`) and permission sets (`ps-`), and an sso plan is full of them.

Route53 hosted zone IDs are matched wherever they appear, not only alone in
quotes: a zone's `id` and `arn` carry them as `/hostedzone/Z...` and
`hostedzone/Z...`, and every `aws_route53_record` id starts with one
(`Z..._name_TYPE`). A zone ID is `Z` plus uppercase alphanumerics with at least
one digit; requiring the digit keeps uppercase words like `ZONE_ID` out.

UUIDs are matched in either case: AWS returns some, such as secret version
IDs, in uppercase.

Pattern matching alone is not enough. Route53 zone IDs, ACM validation tokens
and PGP/password blobs have no distinctive shape, so they are also redacted by
the attribute name that carries them.

Usage:
    python3 @bin/scripts/redact_plan.py /tmp/plan-clean.txt > /tmp/plan-redacted.txt
    python3 @bin/scripts/redact_plan.py --scan /tmp/plan-redacted.txt   # exits 1 on a leak
"""

from __future__ import annotations

import argparse
import re
import sys

# IAM Identity Center IDs, using the character sets of the SSO Admin API ARN
# patterns rather than the lowercase hex seen in practice, so a valid ID never
# survives. The ends are lookarounds, not \b: these sets include "-", "." and
# "/", which can be the last character of an ID.
_START, _END = r"(?<![A-Za-z0-9-])", r"(?![A-Za-z0-9])"
SSO_INSTANCE_ID = _START + r"(?:sso)?ins-[A-Za-z0-9.-]{16}" + _END
IDENTITY_STORE_ID = _START + r"d-[0-9a-f]{10}" + _END
SSO_APPLICATION_ID = _START + r"apl-[A-Za-z0-9]{16}" + _END
SSO_PERMISSION_SET_ID = _START + r"ps-[A-Za-z0-9./-]{16}" + _END

# Either case -- see module docstring.
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"

# Route53 hosted zone ID, wherever it appears -- see module docstring. "_" may
# follow it (record IDs), so the end excludes only alphanumerics.
ZONE_ID = r"(?<![A-Za-z0-9])Z(?=[A-Z0-9]*[0-9])[A-Z0-9]{9,31}(?![A-Za-z0-9])"

SUBSTITUTIONS: list[tuple[str, str]] = [
    # UUIDs first -- see module docstring.
    (UUID, "<UUID>"),
    (r"\b\d{12}\b", "<ACCOUNT_NAME_ACCOUNT_ID>"),
    # IAM Identity Center -- see module docstring.
    (SSO_INSTANCE_ID, "<SSO_INSTANCE_ID>"),
    (IDENTITY_STORE_ID, "<IDENTITY_STORE_ID>"),
    (SSO_APPLICATION_ID, "<SSO_APPLICATION_ID>"),
    (SSO_PERMISSION_SET_ID, "<SSO_PERMISSION_SET_ID>"),
    (r"(AKIA|ASIA)[A-Z0-9]{16}", "***"),
    (ZONE_ID, "<ZONE_ID>"),
    # by attribute name, for values with no recognisable shape
    (r'(zone_id|hosted_zone_id)(\s*)= "[^"]*"', r'\1\2= "<ZONE_ID>"'),
    (r'(pgp_key|encrypted_secret|encrypted_password|password)(\s*)= "[^"]*"', r'\1\2= "***"'),
    (r'(resource_record_value|validation_record_fqdns?)(\s*)= "[^"]*"', r'\1\2= "<VALIDATION>"'),
]

LEAK_SCAN = re.compile(
    r"\b\d{12}\b"
    r"|arn:aws:iam::\d"
    r"|AKIA|ASIA"
    r"|-----BEGIN"
    + "|" + "|".join([UUID, ZONE_ID, SSO_INSTANCE_ID, IDENTITY_STORE_ID, SSO_APPLICATION_ID, SSO_PERMISSION_SET_ID])
)


def redact(text: str) -> str:
    for pattern, replacement in SUBSTITUTIONS:
        text = re.sub(pattern, replacement, text)
    return text


def scan(text: str) -> list[tuple[int, str]]:
    return [(n, line) for n, line in enumerate(text.splitlines(), 1) if LEAK_SCAN.search(line)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="plan excerpt to read")
    parser.add_argument("--scan", action="store_true",
                        help="only scan for leaks; exit 1 if any remain")
    args = parser.parse_args(argv)

    text = open(args.path, encoding="utf-8").read()

    if args.scan:
        leaks = scan(text)
        for n, line in leaks:
            print(f"{args.path}:{n}: {line.strip()}", file=sys.stderr)
        if leaks:
            print(f"{len(leaks)} unredacted line(s)", file=sys.stderr)
            return 1
        print("clean", file=sys.stderr)
        return 0

    out = redact(text)
    leaks = scan(out)
    for n, line in leaks:
        print(f"LEAK line {n}: {line.strip()}", file=sys.stderr)
    sys.stdout.write(out)
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main())
