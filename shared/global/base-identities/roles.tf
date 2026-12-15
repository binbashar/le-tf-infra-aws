#
# IAM Roles
#

#
# Assumable Role Cross-Account: DeployMaster
#
module "iam_assumable_role_deploy_master" {
  source = "github.com/binbashar/terraform-aws-iam.git//modules/iam-assumable-role?ref=v5.60.0"

  trusted_role_arns = [
    "arn:aws:iam::${var.accounts.security.id}:root",
  ]

  # sts:TagSession is required by aws-actions/configure-aws-credentials@v4 (session tagging)
  # sts:SetSourceIdentity preserves caller identity for CloudTrail auditing
  trusted_role_actions = [
    "sts:AssumeRole",
    "sts:SetSourceIdentity",
    "sts:TagSession",
  ]

  create_role = true
  role_name   = "DeployMaster"
  role_path   = "/"

  #
  # MFA setup
  #
  role_requires_mfa    = false
  mfa_age              = 86400 # Maximum CLI/API session duration in seconds between 3600 and 43200
  max_session_duration = 10800 # Max age of the session (in seconds) when assuming roles
  custom_role_policy_arns = [
    aws_iam_policy.deploy_master_access.arn
  ]

}

#
# Assumable Role Cross-Account: OrganizationAccountAccessRole
#
module "iam_assumable_role_oaar" {
  source = "github.com/binbashar/terraform-aws-iam.git//modules/iam-assumable-role?ref=v5.60.0"

  trusted_role_arns = [
    "arn:aws:iam::${var.accounts.management.id}:root"
  ]

  create_role           = true
  role_name             = "OrganizationAccountAccessRole"
  admin_role_policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
  attach_admin_policy   = true
  role_path             = "/"

  #
  # MFA setup
  #
  role_requires_mfa    = true
  mfa_age              = 7200 # Maximum CLI/API session duration in seconds between 3600 and 43200
  max_session_duration = 3600 # Max age of the session (in seconds) when assuming roles

}

#------------------------------------------------------------------------------
# Github OIDC Integration
#------------------------------------------------------------------------------
locals {
  # Only grant permission to assume this role to this repo/branch
  github_oidc_allowed_branches = [
    "repo:binbashar/demo-google-microservices:ref:refs/heads/master",
    "repo:binbashar/le-emojivoto:ref:refs/heads/master",
  ]
}

resource "aws_iam_role" "github_actions_role" {
  name        = "${local.environment}-github-actions-oidc"
  description = "Github OIDC integration for Github Actions"
  tags        = merge(local.tags, { Name = "github-oidc-workflows" })
  assume_role_policy = jsonencode({
    Version = "2012-10-17",
    Statement = [
      {
        Sid    = "GithubActionsAssumeRoleWithIdp",
        Effect = "Allow",
        Action = [
          "sts:AssumeRoleWithWebIdentity"
        ],
        Principal = {
          Federated = aws_iam_openid_connect_provider.aws_github_oidc.arn
        },
        Condition = {
          StringLike = {
            "token.actions.githubusercontent.com:sub" = local.github_oidc_allowed_branches,
          },
          StringEquals = {
            "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          }
        }
      }
    ]
  })

  # Had to add this because Tofu kept wanting to apply the same tags updates everytime
  lifecycle {
    ignore_changes = [tags]
  }
}

resource "aws_iam_role_policy_attachment" "github_actions_oidc" {
  role       = aws_iam_role.github_actions_role.name
  policy_arn = aws_iam_policy.github_actions_oidc.arn
}

