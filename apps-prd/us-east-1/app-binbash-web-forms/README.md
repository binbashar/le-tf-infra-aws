# app-binbash-web-forms

The AWS backend for the careers application form on www.binbash.co.

`binbash-web` is a static export (`output: 'export'`) and cannot have an API route, so the form
posts here instead. Design spec: `bb-sales-tools/docs/superpowers/specs/2026-09-08-careers-application-form-design.md`.

```
POST https://forms.binbash.co/careers-application
  → API Gateway HTTP API (CORS: www.binbash.co, binbash.co · throttle 1 rps / burst 10)
  → Lambda careers-application (python3.13)
  → SES v2, branded with the inline logo — or, if that raises, SES v1 with the logo-free email
      From careers@binbash.co  To people@binbash.com.ar  Reply-To: the applicant
```

## The application email

The people team decides from each email whether to reply, so it carries the binbash brand and puts
triage first: who applied for what, summary chips, Reply / LinkedIn / View posting buttons, the
candidate's message, then the details. Layout and rationale:
`bb-sales-tools/docs/superpowers/specs/2026-12-11-careers-dba-engineer-and-application-email-design.md` §5.2.

`render()` builds two variants from one template, with the logo and without it, and `deliver()`
sends one of them, so the logo can never cost an application:

| Path | When | How | Logged |
|---|---|---|---|
| rich | the logo loaded at cold start | SES v2 `SendEmail`, `Content.Simple` with `binbash-logo.png` attached inline (`ContentId` `binbash-logo`) | `application sent for role=<slug> path=rich` |
| plain | the rich send raised, for any reason | SES v1 `SendEmail` with the logo-free HTML: the function's original send, unchanged | `FALLBACK_MESSAGE` (`branded email failed; falling back to the logo-free email`) with the traceback, then `… path=plain` |
| plain | the logo could not be read at cold start | SES v1 directly; the cold start logs one warning | `… path=plain` |

Only an SES v1 failure loses an application: the handler then logs `SES send failed` and answers
500, as it always has. The rich send makes one attempt, and its socket waits are capped: 1 s to
connect and 3 s for each read. A hung SES v2 endpoint therefore gives up after about 4 s, leaving the
fallback most of the function's 10 s. Those caps are not a wall-clock deadline: a response that
trickles in keeps resetting the read timer, and the DNS lookup and building the client sit outside
them. A rich send whose response is lost after SES accepted the message can produce a duplicate
email; a duplicate beats a lost application.

Which path recent applications took:

```
CAREERS_FUNCTION=bb-apps-prd-careers-application   # this layer's careers_application_function_name output
aws logs filter-log-events \
  --log-group-name "/aws/lambda/${CAREERS_FUNCTION}" \
  --filter-pattern '"application sent for role="'
```

**The logo.** `src/careers-application/binbash-logo.png` is the site's nav wordmark rasterised onto
the header's ink, so Gmail's mobile dark mode cannot leave a white logo on white. The `<img>`
declares `LOGO_WIDTH` × `LOGO_HEIGHT` (122 × 24) and the PNG must stay at twice that, 244 × 48, to
stay sharp on a retina screen; a test checks the ratio. To regenerate it from a bb-sales-tools
checkout:

```
SALES_TOOLS=~/path/to/bb-sales-tools   # your bb-sales-tools checkout
rsvg-convert -w 244 -h 48 --background-color '#181917' \
  "${SALES_TOOLS}/apps/binbash-web/public/images/binbash/binbash-nav-icon.svg" \
  -o src/careers-application/binbash-logo.png
```

**IAM.** SES v2's `SendEmail` authorises as the same `ses:SendEmail` action as v1, on the same
identity, so `iam.tf` did not change. `aws iam simulate-principal-policy` cannot prove the rich path:
the two versions share the action name, so it answers "allowed" either way. Only a real send by the
function can. If the rich path is ever denied, the fallback keeps applications arriving and the log
says `path=plain`.

**Tests.** No workflow runs them; run them before opening a PR that touches the function:

```
python3 -m venv /tmp/venv-careers && /tmp/venv-careers/bin/pip install -q pytest boto3
cd src/careers-application && /tmp/venv-careers/bin/python -m pytest -q
```

## SES account status

Verified 2026-09-08 against apps-prd/us-east-1:

```
aws sesv2 get-account
  ProductionAccessEnabled  true        <- authoritative; not the sandbox
  SendingEnabled           true
  EnforcementStatus        HEALTHY

aws ses get-send-quota
  Max24HourSend            50000.0     the sandbox cap is 200.0
  MaxSendRate              14.0 /sec

aws ses get-identity-dkim-attributes --identities binbash.co
  DkimEnabled              true
  DkimVerificationStatus   Success
```

The account has **SES production access**, so `var.ses_sandbox` correctly defaults to `false` and
recipients need no verification of their own. The `binbash.co` domain identity is verified with DKIM
(by `apps-prd/us-east-1/app-ai-lab`), which is what lets `ses_from_email` be any `@binbash.co`
address without further setup. `people@binbash.com.ar` is deliberately *not* a verified identity —
outside the sandbox it does not need to be.

`ses.tf` is therefore inert as configured: gated on `var.ses_sandbox`, it creates nothing. It stays in
the tree because SES production access is an account-level grant AWS can revoke, and if that ever
happens flipping the variable to `true` creates an `aws_ses_email_identity` for
`var.careers_recipient` — which a human must then verify by clicking the link AWS emails, or mail to
that address is rejected outright.

`MaxSendRate` of 14/sec also puts the stage throttle in context: at 1 rps this layer can consume at
most ~7% of the account's per-second send rate, leaving headroom for `app-ai-lab`'s notifications,
which share the quota.

## Apply order

This layer's custom domain needs a validated certificate, which lives elsewhere:

1. `apps-prd/us-east-1/security-certs` — creates and validates `forms.binbash.co`
2. this layer
3. the `bb-sales-tools` frontend PR — dead until `forms.binbash.co` resolves

The SES send quota no longer gates step 1 — it is confirmed as production access above.

**A role must be in `ROLES` before the site offers it.** The function rejects a role it does not
know with a 400, and the applicant's message is lost with it. So a new opening is applied here
first, and the bb-sales-tools PR that adds it to the form merges only after that apply — as with
`dba-engineer` (2026-12-11).

## API Gateway access logs

This is an HTTP API (v2), not a REST API (v1) — the account-wide CloudWatch Logs role ARN
and resource-policy setup that v1 requires (`aws_api_gateway_account`, a policy for
`apigateway.amazonaws.com` capped at 10 per account/region) does not apply here. HTTP API
delivers access logs as CloudWatch vended logs: AWS grants `delivery.logs.amazonaws.com`
write access to the destination log group itself, scoped to that one log group, the first
time a stage's `access_log_settings` targets it — no resource policy of ours to write or
collide with. `apps-devstg/us-east-1/tools-apigw-apps-proxy --` uses the same shape
(`default_stage_access_log_destination_arn` pointed at a plain `aws_cloudwatch_log_group`,
no resource policy), but that layer's trailing ` --` marks it disabled and excluded from
deployment and Atlantis autodiscover, so it has never actually been applied. It is a code
reference for the mechanism, not a working precedent.

The `format` map is still worth double-checking on a first apply: a misspelled `$context`
variable does not error, it just delivers an empty field for that key. If access logging
still blocks the apply for some other reason, dropping the `access_log_settings` block is
a safe escape hatch — it is not load-bearing for the route itself.

## Alarms

`monitoring.tf` defines two alarms, both notifying the `notifications` layer's SNS -> Lambda ->
Slack topic (`sns_topic_arn_monitoring`) — the same pipeline `app-binbash-web/monitoring.tf` uses.

| Alarm | Fires when | Source |
|---|---|---|
| `…-send-failures` | An application was accepted but never emailed — the submission is **lost** | Log metric filter on the Lambda's log group |
| `…-function-errors` | The invocation never completed: timeout, OOM, cold-start import failure | `AWS/Lambda` `Errors` |

**Why the first one reads the log group instead of the `Errors` metric.** `lambda_handler` catches
every exception and *returns* a 500 payload rather than letting it escape, so to Lambda a failed SES
send is a **successful invocation** — `Errors` stays at 0 through exactly the failure this layer most
needs to know about. An `Errors >= 1` alarm alone would have been decorative. The two alarms cover
disjoint halves: one for "the function answered 500", one for "the function never answered".

The metric filter matches the literal strings `SES send failed` and `unhandled error in
lambda_handler`. **Those are a contract with `lambda_function.py`** — renaming either
`LOGGER.exception()` message would silently disarm the alarm. Tests hold both ends:
`test_layer_3_both_paths_failing_answers_500_with_the_alarm_phrase` and
`test_an_unhandled_exception_logs_the_alarm_phrase` pin the phrases on the Python side, and
`test_the_fallback_cannot_trip_the_lost_application_alarm` reads this layer's `monitoring.tf` to
check both phrases are still in the filter and that `FALLBACK_MESSAGE` contains neither. A fallback
is an application that _was_ delivered, just without the logo, so it must not page anyone. The
tests only help if someone runs them (see [Tests](#the-application-email)).

## What is deliberately not here

No datastore. An application that fails to send is not recoverable from anywhere — the alarms above
tell you it happened and the Lambda's log group has the traceback, but the submission itself is gone.
See spec §8.4: that was a decision, not an omission.
