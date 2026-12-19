# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository Overview

This is the **Binbash Leverage Reference Architecture** - a comprehensive OpenTofu-based AWS infrastructure solution that implements enterprise-grade cloud architecture patterns.

### Purpose
- Provides a complete multi-account AWS infrastructure setup using OpenTofu (migrated from Terraform)
- Implements security, networking, and application layers following AWS best practices
- Serves as a reference implementation for scalable cloud infrastructure
- Supports multiple environments (development, staging, production) across different AWS accounts

### Key Features
- **Multi-account AWS organization structure**: management, security, shared, network, apps-devstg, apps-prd, data-science
- **Layered architecture** with clear separation of concerns and dependencies
- **Automated infrastructure deployment** using Leverage CLI with OpenTofu
- **Built-in security compliance** and monitoring across all layers
- **Container orchestration support** (ECS, EKS) for modern workloads
- **Data lake and analytics capabilities** including ML/AI workloads with AWS Bedrock
- **Comprehensive backup and disaster recovery** strategies
- **Cost optimization** with built-in Infracost integration
- **OpenTofu plan CI** on pull requests (`.github/workflows/tofu-plan.yml`)

### Advanced Capabilities
- **AWS Bedrock integration** for AI/ML workloads and document processing
- **Event-driven architectures** using EventBridge, Lambda, and SQS
- **Multi-region deployment** support (us-east-1 primary, us-east-2 DR)
- **Comprehensive monitoring** with CloudWatch, logging, and alerting
- **Security-first approach** with KMS encryption, IAM least privilege, and audit trails

## Core Principles & Best Practices

### OpenTofu/Terraform Best Practices
- Write concise, well-structured OpenTofu code with clear examples
- Organize resources into reusable, versioned modules
- Use variables and locals for all configurable values; avoid hardcoding
- Structure files logically: main config, locals, variables, outputs, modules
- Follow the [Leverage AWS directory structure](https://leverage.binbash.co/user-guide/ref-architecture-aws/dir-structure)
- Always run `leverage tofu format` for formatting and `leverage tofu validate` for validation
  (the subcommand is `format`, not `fmt` — `fmt` errors with `No such command`)

### Module Guidelines
- **Always prefer Binbash Leverage modules** - Check the [module library](https://github.com/binbashar/le-dev-tools/blob/master/terraform/Makefile) first
- Only create new modules if no suitable Leverage module exists
- Use outputs to pass data between modules
- Follow semantic versioning for modules
- Document modules with examples and clear input/output definitions

### Security Practices
- Never hardcode sensitive values; use AWS Secrets Manager or environment variables
- Enable encryption for all storage and communication
- Define access controls and security groups for each resource
- Follow [AWS Well-Architected Framework](https://aws.amazon.com/architecture/well-architected)
- Store sensitive data in AWS Secrets Manager ([example layer](https://github.com/binbashar/le-tf-infra-aws/tree/master/apps-devstg/us-east-1/secrets-manager))

### Git Commit Practices
- **DO NOT include AI tool attributions** in commit messages (no "Co-Authored-By: Claude" or similar)
- **DO NOT add Claude Code watermarks** or references to AI assistance in commits
- Keep commit messages professional and focused on the technical changes
- Never commit `tfplan` binary files or test PDF/binary documents

### Sensitive Information in PRs and Comments
- **Never expose AWS account IDs** in PR descriptions, comments, or plan outputs — replace with `<ACCOUNT_NAME_ACCOUNT_ID>` (e.g., `<SECURITY_ACCOUNT_ID>`)
- **Never expose AWS access key IDs or secrets** — replace entirely with `***`
- **Obfuscate PGP keys, ARNs with account IDs, and any IAM credential identifiers** before posting plan outputs
- When posting `leverage tofu plan` output to PRs, always review and redact sensitive values before sharing

### Standard workflow: posting a `tofu plan` to a PR for review

Every infra change is reviewed via its plan **before** it is applied — **never `apply` from
automation or from the PR; applying is a human step after approval.** Attach the plan to the
PR with this exact, repeatable procedure so no sensitive data leaks:

1. **Generate** the plan from the layer directory, with color codes off:
   ```bash
   cd {account}/{region}/{layer}
   .venv/bin/leverage tofu plan -no-color > /tmp/plan.txt 2>&1
   ```
2. **Keep only the execution-plan action section** — everything from
   `OpenTofu will perform the following actions:` through
   `Plan: N to add, N to change, N to destroy.` **Drop the `Refreshing state... [id=...]`
   log**: those lines embed account IDs (inside ARNs), IAM usernames, account aliases and
   resource IDs, and add no review value — whereas the action section shows changed
   attributes as `(known after apply)` and is inherently free of those identifiers.
   ```bash
   awk '/will perform the following actions/{f=1} f' /tmp/plan.txt > /tmp/plan-clean.txt
   ```
3. **Redact + scan** the excerpt with `@bin/scripts/redact_plan.py`, which does both and
   exits non-zero if anything survives:
   ```bash
   python3 @bin/scripts/redact_plan.py /tmp/plan-clean.txt > /tmp/plan-redacted.txt
   python3 @bin/scripts/redact_plan.py --scan /tmp/plan-redacted.txt   # prints "clean", exit 0
   ```
   **Do not hand-roll this with `sed`.** BSD/macOS `sed -E` silently ignores `\b`, so the
   obvious `sed -E 's/\b[0-9]{12}\b/.../'` is a **no-op on a Mac** and leaves every account ID
   in place; BSD wants `[[:<:]]`/`[[:>:]]` while GNU wants `\b`, so no single sed expression is
   portable, and this procedure must run on both macOS and Linux (CI). The script also gets two
   things right that a quick regex does not: it redacts **UUIDs before bare digit runs** (else
   `\d{12}` chews through a UUID's digit groups and the scan passes on the mangled result), and
   it redacts **by attribute name** as well as by pattern, because Route53 zone IDs, ACM
   validation tokens and `pgp_key`/password blobs have no distinctive shape and a pattern-only
   pass reports clean while leaking them.
   Placeholders use the named form, e.g. `<MANAGEMENT_ACCOUNT_ID>` (see the bullets above).
4. **Embed** the redacted excerpt (`/tmp/plan-redacted.txt`) in the PR body inside a collapsible `<details>` block with a
   ```` ```text ```` fence (keep the What / Why / References sections intact). Never paste the
   raw refresh log.
5. **Review only — do not apply or merge from automation.** A human runs `leverage tofu apply`
   after approval, or, for layers onboarded to CI apply, comments `/tofu apply` on the PR
   (`docs/tofu-plan-apply/tofu-apply.md`). Claude never posts `/tofu apply` itself. Never commit the
   `tfplan` binary (see the Git rule above).

## Essential Commands

### Leverage CLI via uv
The `leverage` CLI is installed in a local venv managed by [uv](https://docs.astral.sh/uv/). The binary lives at `.venv/bin/leverage` in the repo root. Since the venv may not be activated in Claude Code's shell, always invoke leverage using its full path:
```bash
.venv/bin/leverage <command>
```

**Important — `leverage tofu` is a wrapper, not native tofu.** Reference: [leverage tofu docs](https://leverage.binbash.co/user-guide/leverage-cli/reference/tofu/tofu/). It only exposes a curated subset of subcommands: `apply`, `destroy`, `force-unlock`, `format`, `import`, `init`, `output`, `plan`, `refresh-credentials`, `validate`, `validate-layout`, `version`. Native tofu subcommands like `state`, `shell`, `console`, `providers`, `workspace`, `graph`, `show`, `get` are **not** available via the wrapper. For state inspection or other unsupported operations, use the native `tofu` binary directly with the layer's backend config (loading the same AWS profile from `*/config/backend.tfvars`).

### Authentication and Setup
```bash
# Authenticate with AWS SSO (interactive — requires browser, user must run manually)
leverage aws sso login

# ...and mint every account's credentials in the same step (leverage >= 3.1.0)
leverage aws sso login --refresh-all

# Re-mint all account credentials without logging in again (needs a live SSO token).
# Smart: skips profiles with >30 min left, warns and continues past accounts whose
# permission set you no longer hold, and prints an "N refreshed, N skipped, N failed"
# summary. Runs from anywhere in the repo — no layer directory needed.
leverage aws sso refresh
leverage aws sso refresh --force    # re-mint even the still-valid ones

# Initialize makefiles (first time setup)
make init-makefiles

# Initialize OpenTofu for a specific layer (run from layer directory)
leverage tofu init
```

> `leverage aws sso refresh` supersedes running `leverage tofu refresh-credentials` from a
> layer for the common "everything expired" case. The layer-scoped command still exists and
> is still what runs automatically before every `leverage tofu` command, but it **hard-exits
> on the first account whose permission set you lack** (`raise_on_permission_error=True`),
> writing nothing — so prefer `aws sso refresh` when several accounts are stale.

### Development Workflow
```bash
# Navigate to specific layer directory (REQUIRED - always work from layer directories)
cd {account}/{region}/{layer}  # e.g., shared/us-east-1/k8s-eks

# Plan changes (use shorthand 'tf' for OpenTofu)
leverage tofu plan

# Apply changes
leverage tofu apply

# Destroy infrastructure
leverage tofu destroy

# Cost analysis (from repository root)
make infracost-breakdown

# Run custom Python tasks
leverage run <task>

# Analyze layer dependencies (run from a layer directory)
leverage run layer_dependency
```

### Testing and Validation
```bash
# Validate configuration
leverage tofu validate

# Format code — always recursive, the wrapper appends -recursive for you
leverage tofu format

# Check formatting without rewriting (extra args pass through to `tofu fmt`)
leverage tofu format -check

# Run tests (not exposed by leverage wrapper — use native tofu)
tofu test
```

### Secret Management
```bash
# Decrypt secrets (Ansible Vault, run from a layer directory)
leverage run decrypt          # decrypts secrets.enc -> secrets.dec.tf

# Encrypt secrets
leverage run encrypt          # encrypts secrets.dec.tf -> secrets.enc, deletes plaintext
```

### FinOps: analysing actual AWS spend
The **`aws-finops`** plugin (`bb-ai-marketplace`, enabled in `.claude/settings.json`) reads the
**management (payer) account** through the bundled `awslabs.billing-cost-management-mcp-server`
MCP server. It is **MCP-only by design and never falls back to the AWS CLI** — if the MCP is not
connected, stop and fix the setup rather than reaching for `aws ce ...`.

```text
/leverage-aws-creds-check --management-only   # preflight; must pass first
/aws-finops-investigate                       # what is happening with the bill
/aws-finops-optimize                          # how to reduce it
/aws-finops-maturity                          # which FinOps capability stage we are at
```

- Reports are written to `docs/finops/` and **committed** — each run is diffed against the last.
- `/aws-finops-maturity` (marketplace v1.9.0+) never writes a full account id: accounts read
  `name (…NNNN)`, last four digits only. Still run `python3 @bin/scripts/redact_plan.py --scan`
  on a report before committing it — this repository is public.
- The MCP inherits `AWS_PROFILE` from the shell that launched Claude Code, so a management
  profile (`bb-management-administrator`) must be exported **before** the session starts; it
  cannot be fixed from inside one.
- `docs/finops/known-charges.md` and `docs/finops/accepted-exceptions.md` are Phase 0
  suppression lists. Add a row when a run flags something the team decides is expected; never
  put dollar amounts in `known-charges.md` (that would let any amount pass under a known name).
- Cost Explorer bills **$0.01 per _paginated_ request** (a multi-page result bills per page, not per call) — a full run is ~10–20 calls, so ~$0.10–$0.20 when they come back single-page.
- Full runbook and the AWS-side prerequisites: `docs/finops/README.md`.

> Distinct from `make infracost-breakdown` and the `aws-cost-estimation` plugin, which price a
> *proposed* change. `aws-finops` reads money already spent.

### Version support guardrail

`make version-support` checks every Kubernetes and RDS/Aurora version **pinned in the tree**
— including disabled layers — against AWS's support lifecycles, so nothing crosses its
end-of-standard-support date into the extended-support surcharge unnoticed.

- A PR touching `**/*.tf` (or the `*.tfvars` the versions resolve through) **fails** if an
  *active* layer pins a version already in extended support, and warns at ≤ 90 days. Disabled
  layers (directory ending `--`) are reported but never fail — removing the `--` makes the layer
  active and the gate applies.
- **A fork PR is not gated.** Forks receive no secrets, so the scanner is skipped entirely and
  the job still reports success. Treat its green check as "did not run", not "passed".
- A monthly sweep (1st of the month) posts to Slack and maintains one tracking issue; it never fails the repo.
- Needs only `eks:DescribeClusterVersions` + `rds:DescribeDBMajorEngineVersions` — catalog
  lookups, so any account's credentials work.
- Runbook and upgrade cadence: `docs/version-support/README.md`.

> Prevention side of the extended-support surcharge. The detection side — spotting it on the
> bill — is `aws-finops`, above.

### Advanced Operations
```bash
# Targeted operations for efficiency
leverage tofu plan -target=resource.name
leverage tofu apply -target=resource.name

# State management (not exposed by leverage wrapper — use native tofu directly,
# loading the AWS profile from the layer's backend.tfvars)
tofu state list
tofu state show resource.name

# Force unlock state (use with caution; supported by the leverage wrapper).
# NOTE the wrapper takes LOCK_ID as a positional argument -- there is no -force
# flag -- and it prompts for confirmation, so pipe `yes` when unattended.
leverage tofu force-unlock <LOCK_ID>
yes yes | leverage tofu force-unlock <LOCK_ID>
```

## Architecture Overview

### Account Structure
The repository follows a multi-account AWS organization pattern:
- **management/** - AWS Organizations, billing, cost management, SSO
- **security/** - Security hub, compliance, monitoring, audit trails
- **network/** - Networking infrastructure, VPCs, transit gateway, network firewall
- **shared/** - Shared services, container registry, DNS, operational tools
- **apps-devstg/** - Development/staging applications and services
- **apps-prd/** - Production applications and services
- **data-science/** - ML/AI workloads, data lake, analytics, Bedrock integration

### Regional Organization
Each account has:
- **global/** - Global resources (IAM, Route53)
- **us-east-1/** - Primary region (North Virginia)
- **us-east-2/** - Secondary region (Ohio) for DR

### Layer Pattern
Within each region, resources are organized into functional layers:
- **base-identities/** - IAM users, groups, roles, policies
- **base-network/** - VPC, subnets, routing
- **base-tf-backend/** - Terraform state backend
- **security-*** - Security components (Config, Hub, GuardDuty)
- **databases-*** - Database resources
- **k8s-*** - Kubernetes infrastructure
- **tools-*** - Operational tools

Directories whose name ends in `--` are **disabled/optional layers**, excluded from active
deployment and from CI layer discovery. Both forms occur in the tree — spaced (`databases-mysql --`)
and attached (`databases-dynamodb--`) — and one carries a trailing space, so tooling must match
`segment.rstrip().endswith("--")`, as `@bin/scripts/version_support/discover.py` does. Matching only
`" --"` silently treats 11 dormant layers as active.

### File Structure per Layer
Each layer follows this standardized pattern:
```text
layer-name/
├── config.tf                    # Provider, backend configuration, and remote state data sources
├── common-variables.tf          # Symlinked shared variables (-> ../../../config/common-variables.tf)
├── locals.tf                    # Tags, computed values, remote state config maps
├── variables.tf                 # Layer-specific input variables
├── outputs.tf                   # Output definitions (consumed by other layers via remote state)
├── main.tf or {resource}.tf    # Resource-specific files
├── .terraform.lock.hcl          # OpenTofu/Terraform lock file
└── DEPLOYMENT.md               # Layer-specific deployment docs (optional)
```

The `locals.tf` always includes a standard tags block:
```hcl
locals {
  tags = {
    Terraform   = "true"
    Environment = var.environment
    Layer       = local.layer_name    # auto-detected from path.cwd
  }
}
```

### Variable and Configuration Hierarchy

Variables flow through three levels, all auto-loaded by Leverage CLI:

1. **`config/common.tfvars`** (repo root) -- project-wide: project name (`bb`), account IDs, SSO config, regions
2. **`{account}/config/account.tfvars`** -- sets `environment` (matches account name) and `sso_role`
3. **`{account}/config/backend.tfvars`** -- backend S3 bucket, profile (`bb-{account}-devops`), DynamoDB table

Every layer symlinks `common-variables.tf -> ../../../config/common-variables.tf` to share a single variable definition file across 100+ layers. This file defines the standard variables (`region`, `profile`, `bucket`, `project`, `environment`, `accounts`, etc.) and a `locals` block that auto-detects `current_region` and `layer_name` from `path.cwd`.

### Cross-Layer Dependencies (Remote State)

Layers reference each other via `data "terraform_remote_state"` blocks, typically defined in `config.tf`. The pattern:

```hcl
data "terraform_remote_state" "base-network" {
  backend = "s3"
  config = {
    region  = var.region
    profile = var.profile
    bucket  = var.bucket
    key     = "{account}/{layer-path}/terraform.tfstate"
  }
}
```

For cross-account references, the profile and bucket change:
```hcl
profile = "${var.project}-{other-account}-devops"
bucket  = "${var.project}-{other-account}-terraform-backend"
```

Complex layers (e.g., `shared/us-east-1/base-network`) use `for_each` over locals maps to manage multiple remote state dependencies from different accounts. Check `locals.tf` for these maps and `config.tf` for the data sources.

Use `leverage run layer_dependency` from any layer directory to see its dependency graph.

### Cross-Account Provider Pattern

Layers needing cross-account access define aliased providers in `config.tf`:

```hcl
provider "aws" {
  region  = var.region
  profile = var.profile                           # current account
}
provider "aws" {
  alias   = "apps-devstg"
  region  = var.region
  profile = "${var.project}-apps-devstg-devops"   # cross-account
}
```

Profile naming: `{project}-{account}-devops` (e.g., `bb-shared-devops`, `bb-network-devops`).

## Key Conventions

### OpenTofu/Terraform State Management
- Each account has its own S3 backend with DynamoDB locking
- State files stored per layer: `{account}/{layer-path}/terraform.tfstate`
- Remote state references enable cross-layer data sharing
- Force unlock only when necessary: `leverage tofu force-unlock <LOCK_ID>` (positional; no `-force` flag, and it prompts)

### Module Sources
Modules are sourced from GitHub repositories:
```hcl
source = "github.com/binbashar/tofu-aws-tfstate-backend.git?ref=v1.0.29"
```

### Naming Conventions
- AWS resources: `{project}-{environment}-{resource}` (e.g., `bb-shared-devops`)
- Project prefix: `${var.project}-${var.environment}-{resource}`
- AWS profiles: `{project}-{account}-{sso-permission-set-lowercased}` (e.g., `bb-shared-devops`,
  `bb-network-devops`, and `bb-apps-prd-devopsprd` for the prod-only `DevOpsPrd` permission set)
- **The profile name is not a free choice — it is derived from the SSO permission set.** Leverage
  builds it as `f"{project}-{account_name}-{sso_role.lower()}"` (`leverage/modules/auth.py`), for
  both `leverage aws sso refresh` and the auto-refresh that precedes every `leverage tofu` command.
  It ignores the `profile` value in `{account}/config/backend.tfvars` when deriving the name, so a
  permission set renamed in `management/global/sso` **must** be followed by renaming the profile
  everywhere it appears in this repo. Skip that and the layer silently keeps reading a profile
  leverage can no longer mint, and every command fails with `ExpiredToken`. Grep for the old name
  before merging: cross-account references live in `network/`, `shared/`, `management/global/organizations`
  and `.github/workflows/security-keys.yml`, not just in the account's own `backend.tfvars`.
- Tags: Consistent tagging with `Terraform`, `Environment`, `Layer` via `local.tags`
- **PRM compliance tag (`aws-apn-id`)**: Every layer carries it. The value comes from
  `local.prm_apn_id`, defined once in `config/common-variables.tf` and keyed on the account
  (`var.environment`): `data-science` maps to `pc:b6t445987ttlzwgcll8zdt8nv` (*GenAI Assessment for
  Startups*, `prod-zw4ehbg5ayh2m`), every other account to `pc:5k5o9j3cjaqzpbiwt7ww6e65o` (*Leverage
  | AWS Modernization (Containers / Serverless)*, `prod-pkadanxklqjdc`). **Never hardcode a `pc:`
  literal in a layer** — write `"aws-apn-id" = local.prm_apn_id` and let the map decide. `make
  prm-tags` enforces this across all 163 layers; the handful that create nothing taggable live in
  `@bin/scripts/prm_tags/allowlist.txt`, each with its reason.
  - **Only Public, Active listings are valid targets.** Several binbash listings are `Restricted`,
    which is de-listed and does not satisfy AWS's "at least one public listing" requirement. Check
    before adopting a new code — no console needed:
    ```bash
    aws marketplace-catalog describe-entity --catalog AWSMarketplace --entity-id prod-xxxxxxxxxxxxx \
      --query 'DetailsDocument.[Description.ProductCode,Description.Visibility]' --output text
    ```
  - **A layer is allowlisted only when it cannot be tagged** — no AWS resources (Kubernetes/Helm
    only), every resource untaggable, or the upstream module exposes no `tags` variable. "This
    service is not in the PRM list" is not a reason: AWS recommends instrumenting everything so
    coverage expansions need no code change, and a tag on an unsupported service is ignored.
  - **Bedrock model invocations are not covered by resource tagging.** Attribution needs an
    Application Inference Profile tagged with `aws-apn-id`, and works only for Amazon/OSS models —
    Anthropic Claude invocations require the User Agent String method instead. See
    [AWS PRM Bedrock docs](https://docs.aws.amazon.com/PRM/latest/aws-prm-onboarding-guide/bedrock-best-practices.html).
  - PRM covers 90 services, not only AI ones. IAM, Organizations, Identity Center, GuardDuty,
    Config, CloudTrail, Inspector and Macie are **not** among them.

### Version Constraints
- **OpenTofu**: **1.13.2**, locally and in CI (`OPENTOFU_VERSION`). Layers still declare `required_version` (`>= 1.0.9` to `~> 1.6`), but **OpenTofu 1.12+ does not enforce `terraform { required_version }`**: it is kept only for Terraform compatibility, and OpenTofu constraints go in the new `language` block. A constraint that excludes 1.13 therefore neither fails nor protects anything. Only binaries older than 1.12 still enforce it.
- **AWS Provider**: ~> 3.0 to ~> 6.0 (most layers use ~> 5.0 or ~> 4.10)
- **AWSCC Provider**: ~> 1.0 (used in Bedrock/AI layers under data-science/)
- **Kubernetes Provider**: ~> 2.11 to ~> 2.23
- **Helm Provider**: ~> 2.11 to ~> 2.13

### Project Configuration Files
- **`build.env`** (repo root): `PROJECT=bb`. There is no toolbox image tag: the current Leverage CLI runs the `tofu` binary on PATH, or the one named by `TF_BINARY` in a `build.env`, which a layer's own `build.env` can override
- **Infracost config**: not committed. `@bin/scripts/infracost_ci` generates it from the layer tree (every active layer, never a `--` one), so a new or renamed layer needs no cost-config edit
- **`renovate.json`**: Automated dependency updates
- **`.pre-commit-config.yaml`**: Enforces `tofu fmt` (`tofu-fmt` hook), JSON validation, trailing whitespace, private key detection
- **`.claude/settings.json`**: Enabled Claude Code plugins and the `bb-ai-marketplace` marketplace pin. Always pin `extraKnownMarketplaces.*.source.ref` to a **released tag**, never a branch or a bare commit — the tag is the public contract the marketplace repo maintains. Adopting a new plugin version is a deliberate bump of that ref, and takes effect only after a Claude Code restart

## Important Development Notes

### Critical Rules
1. **Prefer the Leverage CLI** - Use `leverage tofu` (or `leverage tf` shorthand) for all supported subcommands (`apply`, `destroy`, `force-unlock`, `format`, `import`, `init`, `output`, `plan`, `refresh-credentials`, `validate`, `validate-layout`, `version`). For unsupported subcommands (`state`, `shell`, `console`, `providers`, `workspace`, `graph`, `show`, `get`, `test`), fall back to the native `tofu` binary, loading the same AWS profile from the layer's `*/config/backend.tfvars`
2. **Always work from specific layer directories** - Commands must be run from layer paths, not repository root
3. **Check layer dependencies** before making changes using `leverage run layer_dependency`
4. **Respect multi-account boundaries** - Changes in one account may affect others through remote state
5. **Follow existing patterns** - Each layer has consistent structure and naming conventions
6. **Module-first approach** - Always check [Binbash module library](https://github.com/binbashar/le-dev-tools/blob/master/terraform/Makefile) before creating custom solutions

### Best Practices
7. **Cost awareness** - Run `make infracost-breakdown` before applying significant changes
8. **Security-first** - Follow AWS Well-Architected Framework and Leverage security guidelines
9. **Documentation** - Reference official [Leverage Documentation](https://leverage.binbash.co) for guidance
10. **Testing** - Use native `tofu test` for module unit tests (the leverage wrapper does not expose `test`) and integrate with CI/CD
11. **Code quality** - Always run `leverage tofu format` and `leverage tofu validate` before commits
12. **CI plan** - `OpenTofu Plan` plans allowlisted layers on PRs; see `docs/tofu-plan-apply/`, which also covers `/tofu apply`. Atlantis is no longer used

### CI / Pre-commit
- CI job "Test and Lint" runs `make pre-commit` → `pre-commit run --all-files`
- Includes the `tofu-fmt` hook, which runs native `tofu fmt` (OpenTofu on PATH, as in CI) on the
  changed `.tf`/`.tfvars` files — run `leverage tofu format` (already recursive) before pushing
- `actions-pinned-by-sha` hook fails on any third-party `uses:` not pinned to a full commit SHA —
  write `owner/action@<sha> # vX.Y.Z`; Renovate (`helpers:pinGitHubActionDigests`) keeps the pins current
- `pretty-format-json` hook sorts keys alphabetically and autofixes — ensure JSON files have sorted keys before pushing
- **Infracost** workflow posts the cost change of the **active layers a PR affects** (CLI v2, `diff@v5`); a PR touching no active layer skips with a notice. Runbook: `docs/infracost/README.md`
- Slack notifications on pipeline success/failure
- **Dependabot and fork PRs get no Actions secrets** (the repo keeps no Dependabot secrets), so
  Infracost and the Slack notifications skip with a `::notice::` instead of failing. On such
  a PR a green Infracost means "did not run", not "passed".
- **No CI here exercises the Leverage CLI itself** — `tofu-plan.yml`/`tofu-apply.yml` call
  native `tofu`. The CLI-against-ref-arch test (`apps-devstg/global/cli-test-layer`) lives in
  the CLI repo (`binbashar/leverage`, job `integration_tests_cli_refarch`), which clones this
  repo's `master` — so keep that layer, even though nothing in this repo applies it. That test
  passes `-var=provisioned=true` to create and destroy the layer's resources in one run, so keep
  the `provisioned` variable (default `false`).
- PR template at `.github/PULL_REQUEST_TEMPLATE.md` uses What? / Why? / Upgrade notes / References
  format. Keep **Upgrade notes** only when whoever pulls the change must act (apply order, destroy
  first, new secret, tool version…), with the exact commands. Otherwise delete it. The draft lists
  titles only, so **whoever publishes a release copies these into its Breaking section first**
- **Release versioning** (`.github/release-drafter.yml`): a `feature` label (autolabeled from a
  `feat:` title) makes the release a minor; only the `major` label, a human decision, makes a
  major; everything else is a patch. `breaking` only routes a PR to the 💣 section. Give a PR one
  type label (topic labels like `security` have no category), and label throwaway PRs
  `skip-changelog`

### @claude on PRs

This repo has the [`anthropics/claude-code-action`](https://github.com/anthropics/claude-code-action) workflow installed (`.github/workflows/claude.yml`). Mention `@claude` in a PR/issue/review comment to trigger an automated review or change.

- **Authentication**: routes through **Amazon Bedrock** using repo-level secrets (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ASSUME_ROLE_ARN_APPS_PRD_ACCOUNT`) configured at `Settings → Secrets and variables → Actions`. The account-suffixed secret name leaves room to add `AWS_ASSUME_ROLE_ARN_<OTHER>_ACCOUNT` secrets in future workflows that target a different account with the same `machine.github.actions.le-cli` credentials.
- **Configuration**: optional repository variables `BEDROCK_MODEL_ID` (defaults to `us.anthropic.claude-sonnet-4-6`) and `AWS_REGION` (defaults to `us-east-1`). Names match the AI Use Case Lab app env vars so the same mental model applies on both sides.
- **Automatic review**: `.github/workflows/claude-review.yml` reviews each non-draft, non-bot, non-fork PR once, on open / reopen / ready-for-review, through the same Bedrock path. Pushes don't re-run it — comment `@claude review` for that.
- **Permissions**: only users with write access to this repo can invoke `@claude`. On this public repo, that gate is what keeps external commenters from draining the Bedrock budget.
- **Troubleshooting**: if a `@claude` invocation never replies, check the workflow run under the **Actions** tab. `issue_comment`-triggered workflows always run from the **default branch** version of `claude.yml`, so changes to the workflow file in a PR won't take effect until the PR is merged to `master`.

### Common GitHub Usernames
- exe → `exequielrafaela`, OJ (Diego Ojeda) → `diego-ojeda-binbash`, Alex → `Alx-binbash`

## Common Troubleshooting

### Docker Container Issues
If you encounter errors like "stat /bin/tofu: no such file or directory":
- Use `leverage tofu` (or `leverage tf` shorthand) instead of direct `tofu` commands
- This maps to OpenTofu and avoids container path issues

### Apple Silicon: AWS provider 6.x hangs with an x86_64 tofu (Rosetta)
**Symptom**: `tofu validate`/`plan` never completes on layers pinning `aws ~> 6.0` —
`terraform-provider-aws` processes spin at ~100% CPU indefinitely, or init/validate fails
with "timeout while waiting for plugin to start". AWS provider 4.x works, 5.x is flaky,
6.x (observed with 6.50.0) effectively hangs.

**Cause**: an x86_64 `tofu` binary in PATH (check with `file $(which tofu)`) runs under
Rosetta 2 on Apple Silicon and selects `darwin_amd64` providers; the AWS provider 6.x
schema load does not complete under emulation. `leverage tofu` invokes the same PATH
binary (no Docker on recent Leverage CLI), so it hangs identically.

**Fix**: use a native `darwin_arm64` OpenTofu (install one, or download a release zip to
`/tmp` for a one-off). When (re)generating `.terraform.lock.hcl`, include hashes for all
platforms so CI (linux) and both macOS architectures verify:
```bash
tofu providers lock -platform=linux_amd64 -platform=linux_arm64 -platform=darwin_amd64 -platform=darwin_arm64
```

### AWS CC Provider Issues
When working with AWS Cloud Control API resources (awscc_*):
- Blueprint version must be numeric string without decimals (e.g., "1" not "1.0")
- Image extraction categories must use valid enums: "CONTENT_MODERATION", "TEXT_DETECTION", "LOGOS"
- Some Bedrock Data Automation features may be in preview

### Bedrock AgentCore (data-science/us-east-1/bedrock-agentcore)
- Uses direct AWSCC resources (not aws-ia module) — see layer CLAUDE.md for details
- Two AWS CLI services: `bedrock-agentcore` (invoke) and `bedrock-agentcore-control` (CRUD)
- `bb-data-science-devops` profile only works inside leverage Docker; use SSO profile for direct CLI calls

### State Lock Issues
If encountering state lock errors:
```bash
# Force unlock (use with caution; supported by the leverage wrapper).
# LOCK_ID is positional; there is no -force flag. Confirm no tofu process is
# still running before unlocking.
yes yes | leverage tofu force-unlock <LOCK_ID>
```

### Debugging
The `leverage tofu` wrapper does not expose `shell` (or other native tofu subcommands like `console`, `state`, `providers`, `workspace`, `graph`, `show`, `get`). For interactive debugging or to use any unsupported subcommand, run the native `tofu` binary directly from the layer directory, loading the AWS profile from `*/config/backend.tfvars`:
```bash
tofu console
tofu state list
```

## Documentation Sources

### Primary References
- **[Leverage Documentation](https://leverage.binbash.co)** - Framework usage, architecture, and best practices
- **[Leverage High-Level Characteristics](https://www.binbash.co/leverage)** - Overview of capabilities
- **[OpenTofu Reference Architecture Code](https://github.com/binbashar/le-tf-infra-aws)** - Main codebase
- **[Leverage CLI](https://github.com/binbashar/leverage)** - CLI tool ([PyPI](https://pypi.org/project/leverage))
- **[Binbash Module Library](https://github.com/binbashar/le-dev-tools/blob/master/terraform/Makefile)** - Complete module library

### External References
- **[OpenTofu Registry](https://registry.terraform.io)** - Provider and module documentation
- **[AWS Well-Architected Framework](https://aws.amazon.com/architecture/well-architected)** - AWS best practices
- **[Digger](https://digger.dev)** - CI/CD integration for OpenTofu workflows
