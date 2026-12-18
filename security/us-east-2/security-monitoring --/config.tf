#=============================#
# AWS Provider Settings       #
#=============================#
provider "aws" {
  region  = var.region_secondary
  profile = var.profile
}

# The Slack webhook secret lives in the shared account, in the primary region.
provider "aws" {
  alias   = "shared"
  region  = var.region
  profile = "${var.project}-shared-devops"
}

#=============================#
# Backend Config (partial)    #
#=============================#
terraform {
  required_version = ">= 1.1.3"

  required_providers {
    aws = "~> 4.31.0"
  }

  backend "s3" {
    key = "security/security-monitoring-dr/terraform.tfstate"
  }
}

data "aws_secretsmanager_secret_version" "slack_hook_url_monitoring" {
  provider  = aws.shared
  secret_id = "/devops/notifications/slack/security"
}
