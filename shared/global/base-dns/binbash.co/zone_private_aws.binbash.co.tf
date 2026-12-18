#
# DNS
#

#
# Private Hosted Zones
#
resource "aws_route53_zone" "private" {
  name = var.private_hosted_zone_fqdn

  vpc {
    vpc_id     = data.terraform_remote_state.vpc-shared.outputs.vpc_id
    vpc_region = var.region
  }

  tags = local.tags
}
