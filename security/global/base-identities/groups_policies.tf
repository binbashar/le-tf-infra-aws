#
# Policies attached to Groups
#

#
# Policy: Assume DeployMaster Role (Cross-Org Accounts)
#
# sts:TagSession is required by aws-actions/configure-aws-credentials@v4 (session tagging).
# sts:SetSourceIdentity preserves caller identity for CloudTrail auditing.
# Both actions must be allowed on the principal's identity policy in addition to the
# target role's trust policy for cross-account session-tagged AssumeRole to succeed.
#
resource "aws_iam_policy" "assume_deploymaster_role" {
  name        = "assume_deploymaster_role"
  description = "Allow assume DeployMaster role in member accounts"

  policy = <<EOF
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Action": [
                "sts:AssumeRole",
                "sts:SetSourceIdentity",
                "sts:TagSession"
            ],
            "Resource": [
                "arn:aws:iam::${var.accounts.shared.id}:role/DeployMaster",
                "arn:aws:iam::${var.accounts.security.id}:role/DeployMaster",
                "arn:aws:iam::${var.accounts.network.id}:role/DeployMaster",
                "arn:aws:iam::${var.accounts.apps-devstg.id}:role/DeployMaster",
                "arn:aws:iam::${var.accounts.apps-prd.id}:role/DeployMaster",
                "arn:aws:iam::${var.accounts.data-science.id}:role/DeployMaster",
                "arn:aws:iam::${var.accounts.management.id}:role/DeployMaster"
            ]
        }
    ]
}
EOF
}
