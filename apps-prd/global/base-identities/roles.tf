#
# IAM Roles
#

#
# Assumable Role Cross-Account: DeployMaster
#
module "iam_assumable_role_deploy_master" {
  source = "github.com/binbashar/terraform-aws-iam.git//modules/iam-assumable-role?ref=v5.60.0"

  trusted_role_arns = [
    "arn:aws:iam::${var.accounts.security.id}:root"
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
  mfa_age              = 43200 # Maximum CLI/API session duration in seconds between 3600 and 43200
  max_session_duration = 3600  # Max age of valid MFA (in seconds) for roles which require MFA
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

#
# Assumable Role Cross-Account: Grafana
#
module "iam_assumable_role_grafana" {
  source = "github.com/binbashar/terraform-aws-iam.git//modules/iam-assumable-role?ref=v5.60.0"

  trusted_role_arns = [
    "arn:aws:iam::${var.accounts.shared.id}:root"
  ]

  create_role = true
  role_name   = "Grafana"
  role_path   = "/"

  #
  # MFA setup
  #
  role_requires_mfa    = false
  mfa_age              = 43200 # Maximum CLI/API session duration in seconds between 3600 and 43200
  max_session_duration = 3600  # Max age of valid MFA (in seconds) for roles which require MFA
  custom_role_policy_arns = [
    aws_iam_policy.grafana_permissions.arn
  ]

}

#
# Drata Auditor (Compliance Provider)
#
module "iam_assumable_role_drata_auditor" {
  source = "github.com/binbashar/terraform-aws-iam.git//modules/iam-assumable-role?ref=v5.60.0"

  trusted_role_arns = [
    "arn:aws:iam::${var.external_accounts.drata.aws_account_id}:root"
  ]

  role_sts_externalid = [
    var.external_accounts.drata.aws_external_id
  ]

  create_role      = true
  role_name        = "DrataAutopilotRole"
  role_description = "Cross-account read-only access for Drata Autopilot"
  role_path        = "/"

  role_requires_mfa = false
  custom_role_policy_arns = [
    "arn:aws:iam::aws:policy/SecurityAudit"
  ]

}


#
# Service-linked roles: AWSServiceRoleForOrganizations, AWSServiceRoleForSupport
# and AWSServiceRoleForTrustedAdvisor. AWS creates them and only AWS can modify
# them, so they are not managed here: these blocks make OpenTofu forget them
# without deleting them from the account. Once applied in every account, the
# blocks can be deleted.
#
removed {
  from = module.iam_assumable_role_service_organizations
  lifecycle {
    destroy = false
  }
}

removed {
  from = module.iam_assumable_role_service_support
  lifecycle {
    destroy = false
  }
}

removed {
  from = module.iam_assumable_role_service_trustedadvisor
  lifecycle {
    destroy = false
  }
}
