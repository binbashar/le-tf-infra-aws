module "permission_sets" {
  source = "github.com/binbashar/terraform-aws-sso.git//modules/permission-sets?ref=0.8.0"

  permission_sets = [
    {
      name                                = "Administrator"
      description                         = "Provides full access to AWS services and resources."
      relay_state                         = local.default_relay_state
      session_duration                    = local.default_session_duration
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.deny_all_via_aws_mcp.json
      policy_attachments                  = ["arn:aws:iam::aws:policy/AdministratorAccess"]
      customer_managed_policy_attachments = []
    },
    {
      name                                = "DevOps"
      description                         = "Provides full access to many AWS services and resources except billing."
      relay_state                         = local.default_relay_state
      session_duration                    = "PT2H"
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.devops.json
      policy_attachments                  = []
      customer_managed_policy_attachments = []
    },
    #
    # Same inline policy as DevOps -- this set exists to gate *who* reaches
    # production, not to grant different permissions there.
    #
    {
      name                                = "DevOpsPrd"
      description                         = "Provides full access to many AWS services and resources except billing, in the apps-prd (production) account."
      relay_state                         = local.default_relay_state
      session_duration                    = "PT2H"
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.devops.json
      policy_attachments                  = []
      customer_managed_policy_attachments = []
    },
    {
      name                                = "FinOps"
      description                         = "Provides access to billing and cost management."
      relay_state                         = local.default_relay_state
      session_duration                    = local.default_session_duration
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.deny_all_via_aws_mcp.json
      policy_attachments                  = ["arn:aws:iam::aws:policy/job-function/Billing"]
      customer_managed_policy_attachments = []
    },
    {
      name                                = "SecurityAuditor"
      description                         = "Provides access for security auditing."
      relay_state                         = local.default_relay_state
      session_duration                    = local.default_session_duration
      tags                                = local.tags
      inline_policy                       = ""
      customer_managed_policy_attachments = []
      policy_attachments = [
        "arn:aws:iam::aws:policy/SecurityAudit",
        "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess"
      ]
    },
    {
      name                                = "ReadOnly"
      description                         = "Provides view-only access to most resources."
      relay_state                         = local.default_relay_state
      session_duration                    = local.default_session_duration
      tags                                = local.tags
      inline_policy                       = ""
      policy_attachments                  = ["arn:aws:iam::aws:policy/job-function/ViewOnlyAccess"]
      customer_managed_policy_attachments = []
    },
    {
      name                                = "GithubAutomation"
      description                         = "GrantsGrants permissions for automation tasks that run on Github Actions."
      relay_state                         = local.default_relay_state
      session_duration                    = local.default_session_duration
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.github_automation.json
      policy_attachments                  = []
      customer_managed_policy_attachments = []
    },
    {
      name             = "MarketplaceAndPartnerCentral"
      description      = "Grants AWS Marketplace seller and AWS Partner Central (APN) access to manage service/product offers and partner programs."
      relay_state      = local.default_relay_state
      session_duration = local.default_session_duration
      tags             = local.tags
      inline_policy    = data.aws_iam_policy_document.marketplaceandpartnercentral.json
      policy_attachments = [
        "arn:aws:iam::aws:policy/AWSMarketplaceSellerFullAccess",
        "arn:aws:iam::aws:policy/AWSMarketplaceFullAccess",
        "arn:aws:iam::aws:policy/AWSPartnerCentralFullAccess",
        "arn:aws:iam::aws:policy/WellArchitectedConsoleFullAccess",
        "arn:aws:iam::aws:policy/job-function/Billing",
      ]
      customer_managed_policy_attachments = []
    },
    {
      name                                = "MarketplaceBuyer"
      description                         = "Provides access to manage AWS MarketPlace product subscriptions."
      relay_state                         = local.default_relay_state
      session_duration                    = local.default_session_duration
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.marketplace_buyer.json
      policy_attachments                  = ["arn:aws:iam::aws:policy/AWSMarketplaceManageSubscriptions"]
      customer_managed_policy_attachments = []
    },
    {
      name             = "MarketplaceAIPublisher"
      description      = "Provides scoped access to publish AI products in AWS Marketplace and Partner Central."
      relay_state      = local.default_relay_state
      session_duration = local.default_session_duration
      tags             = local.tags
      inline_policy    = data.aws_iam_policy_document.deny_all_via_aws_mcp.json
      policy_attachments = [
        "arn:aws:iam::aws:policy/AWSMarketplaceSellerProductsFullAccess",
        "arn:aws:iam::aws:policy/AWSPartnerCentralFullAccess",
      ]
      customer_managed_policy_attachments = []
    },
    {
      name                                = "DataScientist"
      description                         = "Provides access to AWS services that have to do with Data Science and MLOps."
      relay_state                         = local.default_relay_state
      session_duration                    = "PT8H"
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.data_scientist.json
      policy_attachments                  = []
      customer_managed_policy_attachments = []
    },
    #
    # Only lets its holders assume binbash-* roles in client accounts. Sessions
    # in the client role are capped at 1 hour anyway (role chaining).
    #
    {
      name                                = "ClientAssessment"
      description                         = "Provides access to assume the roles clients create for binbash assessments."
      relay_state                         = local.default_relay_state
      session_duration                    = local.default_session_duration
      tags                                = local.tags
      inline_policy                       = data.aws_iam_policy_document.client_assessment.json
      policy_attachments                  = []
      customer_managed_policy_attachments = []
    },
  ]
}
