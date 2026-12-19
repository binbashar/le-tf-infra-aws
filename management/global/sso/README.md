# Reference Architecture: IAM Identity Center (AWS SSO)

## Overview
This layer manages the AWS IAM Identity Center organization instance that lives in the
**management** account (`us-east-1`):

| File | Contents |
|---|---|
| `locals.tf` | `users`, `groups` and the derived `users_groups_membership` map |
| `users_groups.tf` | `aws_identitystore_user` / `_group` / `_group_membership` resources |
| `permission_sets.tf` + `policies.tf` | Permission sets and their inline/managed policies |
| `account_assignments.tf` | Which group gets which permission set on which account |
| `client-vpn-application.tf` | SSO-integrated AWS Client VPN custom SAML application |

## Leverage Documentation

- **How it works**
    - [Identities](https://leverage.binbash.co/user-guide/ref-architecture-aws/features/identities/identities/)
- **User guide**
    1. [Configurations](https://leverage.binbash.com.ar/user-guide/ref-architecture-aws/configs/)
    2. [Workflow](https://leverage.binbash.com.ar/user-guide/ref-architecture-aws/workflow/)

---

## AWS Terraform Management

### Add/remove a user
1. Go to `management/global/sso`.
2. Edit `locals.tf` and add/remove the entry in the local `users` map. The map key is the
   short username, and `email` must be the user's primary email — Identity Center uses it as
   `user_name`, so the two have to match for sign-in to work.
3. List every group the user belongs to in their `groups` attribute. Each value must be a key
   of the local `groups` map.
4. Run the [Terraform workflow](https://leverage.binbash.com.ar/user-guide/ref-architecture-aws/workflow/) to apply the changes.

### Add/remove a group
1. Edit the local `groups` map in `locals.tf`.
2. If the new group is meant to grant AWS access, add its account assignments in
   `account_assignments.tf`.
3. **Two-step apply**: the `account-assignments` module looks the principal up by name (a
   `data "aws_identitystore_group"` on `DisplayName`), so the group must exist *before* the
   assignment that references it — otherwise `plan` itself fails to resolve the data source.
   Apply the group first, then the assignment (same when renaming or removing a referenced
   group):
   ```bash
   leverage tofu apply -target='aws_identitystore_group.default["<group_key>"]'
   leverage tofu apply
   ```

### Production (`apps-prd`) access

Production is **not** reachable through the `devops` group. The `DevOps` permission set is
assigned to every account *except* `apps-prd`; `apps-prd` is assigned only to the `devopsprd`
group (display name `DevOpsPrd`), so production access is an explicit membership rather than a
side effect of being on the DevOps team.

`DevOpsPrd` carries the **same inline policy** as `DevOps` (`data.aws_iam_policy_document.devops`)
and the same `PT2H` session — it gates *who* reaches production, not *what* they can do there.
If prod ever needs different permissions, give it its own policy document rather than editing the
shared one.

To grant or revoke production access, add or remove `"devopsprd"` in the user's `groups` list in
`locals.tf` and run the Terraform workflow. Note that `readonly` and `securityauditor` still carry
their own `apps-prd` assignments, so those groups retain view-only access independently of this.

### Client assessment access (`ClientAssessment`)

When a client creates a role in their own AWS account for a binbash assessment, binbash
engineers reach it through the `ClientAssessment` permission set, assigned only to the
`clientassessment` group (display name `ClientAssessment`) in `apps-devstg`. The permission set
grants nothing but `sts:AssumeRole` on `arn:aws:iam::*:role/binbash-*`; what the engineer can do
in the client account is defined by the client's role.

Ask the client to:
1. Name the role `binbash-<something>` (e.g. `binbash-readonly-assessment`).
2. Trust the `apps-devstg` account and restrict it to this permission set:
   ```json
   "Principal": { "AWS": "arn:aws:iam::<apps-devstg-account-id>:root" },
   "Condition": {
     "ArnLike": {
       "aws:PrincipalArn": "arn:aws:iam::<apps-devstg-account-id>:role/aws-reserved/sso.amazonaws.com/*AWSReservedSSO_ClientAssessment_*"
     }
   }
   ```

> **This repository is public.** Never add client names, account IDs or role ARNs here; the
> `binbash-*` naming convention is what scopes the permission set.

To grant or revoke access, add or remove `"clientassessment"` in the user's `groups` list in
`locals.tf`. Creating the group needs the two-step apply described above.

### Kiro subscriptions (Pro — USD 20 / user / month)

Kiro seats are **not** provisionable with OpenTofu. As of 2026-09, subscription assignment is a
console-only operation:

- the AWS provider has no `q`/`kiro` service (only `qbusiness`, `qldb`, `quicksight`), and there
  is no `awscc`/CloudFormation resource type either;
- no `kiro` / `qdeveloper` / `user-subscriptions` client exists in the published AWS SDK models,
  so there is no `aws` CLI verb and therefore no `local-exec` fallback;
- the `q:CreateAssignment` / `q:UpdateAssignment` IAM actions exist but are console-internal.

What *is* managed here is the **seat roster**. Kiro subscribes an IAM Identity Center group as a
unit, so the `kiropro` group (display name `KiroPro`) carries the seats:

- it is deliberately **absent from `account_assignments.tf`**, so it is bound to no permission
  set and grants no AWS access — it only exists to hold Kiro seats;
- one group per tier. If a Pro+ / Power seat is ever needed, add a sibling group (e.g.
  `kiroproplus`) rather than mixing tiers in one group.

**One-time console step** (after the group is applied): Amazon Q Developer console → **Kiro** →
**Access management** → **Groups** tab → **Add group**. The *Assign groups* dialog stays empty
until you type, so search for `KiroPro`, select it and choose **Done**.

That dialog has no tier selector — the tier comes from the **Kiro profile plan**, managed with the
**Change plan** / **Deactivate plan** buttons on the same page, so confirm the profile sits on
**Kiro Pro** (USD 20/user/month). Once assigned, the Groups tab lists the group as `Subscribed`
with its plan and user count, and the `AWSServiceRoleForUserSubscriptions` service-linked role
keeps the subscriptions in sync as the group membership changes.

> Group-based subscriptions are not immediate: the console warns of a delay of **up to 24 hours**
> before members can actually access the subscription.

**Granting or revoking a seat afterwards** is a code change only:
1. Add or remove `"kiropro"` in the user's `groups` list in `locals.tf`.
2. Run the Terraform workflow.
3. Confirm the seat count under **Kiro → Access management → Subscriptions** — each member is
   billed at USD 20/month, allowing for the same up-to-24-hour propagation delay.

Re-check whether a first-class resource has shipped before assuming this is still the case:
[Subscribe your team](https://kiro.dev/docs/enterprise/subscribe/) ·
[Kiro enterprise IAM](https://kiro.dev/docs/enterprise/iam/)

### Amazon Quick seats (Admin / Author / Reader)

Amazon Quick (formerly QuickSight) reads IAM Identity Center group membership directly, so the
same roster-as-code idea as `kiropro` applies — with one difference: **Quick needs no console
step at all.** Both halves are managed as code, so a seat is granted here and nowhere else.

| Group (key) | Display name | Quick role | Price |
|---|---|---|---|
| `quickadmin` | `QuickAdmin` | `ADMIN` | USD 24 / user / month |
| `quickauthor` | `QuickAuthor` | `AUTHOR` | USD 24 / user / month |
| `quickreader` | `QuickReader` | `READER` | USD 3 / user / month |

Like `kiropro`, all three are **absent from `account_assignments.tf`** — bound to no permission
set, granting no AWS access. Membership buys a Quick seat and nothing else. One group per role;
add a sibling group rather than mixing tiers.

**Granting or revoking a seat**: add or remove the group key in the user's `groups` list above
and run the Terraform workflow. That is the whole procedure — with one exception. A Quick role
mapping only persists if its group already has a member, so a group that is currently empty is
deliberately left unmapped in the quick-suite layer. `QuickReader` is in that state today:
granting the *first* reader also needs `READER = "QuickReader"` added to `quick_role_memberships`
there. Readers after the first are the usual one-liner.

The subscription itself and the group → role mappings live in
[`data-science/us-east-1/quick-suite`](../../../data-science/us-east-1/quick-suite/README.md) —
Quick is hosted in the **data-science** account while authenticating against this organization
instance, which AWS supports as long as both sit in the same organization and the same region.
That layer must be applied **after** these groups exist. Read that README before changing anything there: every
argument on `aws_quicksight_account_subscription` is `ForceNew` with no `Update`, so an
in-place edit plans a destroy/create of the entire paid subscription.

The Pro tiers (`Admin Pro` / `Author Pro` / `Reader Pro`) are deliberately not set up — they add
a USD 250 per-account monthly infrastructure fee on top of the per-seat price.

[Managing user access with IAM Identity Center](https://docs.aws.amazon.com/quick/latest/userguide/managing-user-access-idc.html) ·
[Amazon Quick user types](https://docs.aws.amazon.com/quick/latest/userguide/user-types.html)

### AWS Client VPN application
The custom SAML application used by AWS Client VPN is created here and assigned to the groups
listed in the local `client_vpn_groups`. Set `enable_sso_client_vpn = false` in `locals.tf` to
tear it down. The VPN endpoint itself lives in `network/us-east-1/client-vpn`.
