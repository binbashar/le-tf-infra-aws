locals {
  tags = {
    Name         = "infra-github-selfhosted-runners"
    Terraform    = "true"
    Environment  = var.environment
    Layer        = local.layer_name
    "aws-apn-id" = local.prm_apn_id
  }
}

locals {
  secrets = jsondecode(data.aws_secretsmanager_secret_version.github_app_selfhosted_runners.secret_string)
}
