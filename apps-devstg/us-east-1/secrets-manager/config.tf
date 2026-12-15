#=============================#
# AWS Provider Settings       #
#=============================#
provider "aws" {
  region  = var.region
  profile = var.profile
}

#=============================#
# Backend Config (partial)    #
#=============================#
terraform {
  required_version = "~> 1.6"

  required_providers {
    aws = "~> 5.0"
  }

  backend "s3" {
    key = "apps-devstg/secrets-manager/terraform.tfstate"
  }
}

#=============================#
# Data sources                #
#=============================#
data "terraform_remote_state" "keys" {
  backend = "s3"

  config = {
    region  = var.region
    profile = var.profile
    bucket  = var.bucket
    key     = "${var.environment}/security-keys/terraform.tfstate"
  }
}
# Note: Commented out while database is not deployed
# data "terraform_remote_state" "apps-devstg-pgsql" {
#   backend = "s3"

#   config = {
#     region  = var.region
#     profile = var.profile
#     bucket  = var.bucket
#     key     = "${var.environment}/databases-pgsql/terraform.tfstate"
#   }
# }

# Note: Commented out while database is not deployed
# data "terraform_remote_state" "apps-devstg-aurora-pgsql" {
#   backend = "s3"

#   config = {
#     region  = var.region
#     profile = var.profile
#     bucket  = var.bucket
#     key     = "${var.environment}/databases-aurora-pgsql/terraform.tfstate"
#   }
# }

# IAM Identity Center DevOps permission set role. Its name suffix is generated
# and changes when the permission set is recreated, so resolve it instead of
# pinning it (same pattern as apps-devstg/us-east-1/k8s-eks-demoapps/cluster).
data "aws_iam_roles" "sso_devops" {
  name_regex  = "^AWSReservedSSO_DevOps_[0-9a-f]+$"
  path_prefix = "/aws-reserved/sso.amazonaws.com/"

  lifecycle {
    postcondition {
      condition     = length(self.arns) == 1
      error_message = "Expected exactly one AWSReservedSSO_DevOps_* role in this account, found ${length(self.arns)}. Check the DevOps permission set assignment in management/global/sso."
    }
  }
}
