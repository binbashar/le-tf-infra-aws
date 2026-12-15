#
# AWS IAM Users: machine accounts only. People sign in through IAM Identity Center
# (management/global/sso); IAM users for people are not allowed.
#
module "machine_user" {
  source = "github.com/binbashar/terraform-aws-iam.git//modules/iam-user?ref=v5.60.0"

  for_each = local.machine_users

  name                    = each.key
  force_destroy           = true
  password_reset_required = true

  create_iam_user_login_profile = false
  create_iam_access_key         = true
  upload_iam_user_ssh_key       = false

  pgp_key = file("keys/${each.value}")
}
