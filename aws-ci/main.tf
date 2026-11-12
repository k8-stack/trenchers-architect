# AWS self-hosted GitHub Actions runners for TrenchersAI (replaces the Azure
# CI cluster + GitHub-hosted linux-arm64-16core). Ephemeral EC2, one job per
# fresh instance, scale to zero. Module: github-aws-runners/github-runner/aws.

data "aws_caller_identity" "current" {}
data "aws_availability_zones" "available" { state = "available" }

# ---------------------------------------------------------------- network
# Public subnets only: runners get a public IPv4 and egress directly, so there
# is no NAT gateway to pay for. Inbound is closed by the module's security group.
module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.7"

  name           = var.prefix
  cidr           = var.vpc_cidr
  azs            = slice(data.aws_availability_zones.available.names, 0, 4)
  public_subnets = [for i in range(4) : cidrsubnet(var.vpc_cidr, 4, i)]

  enable_nat_gateway      = false
  map_public_ip_on_launch = true
  enable_dns_hostnames    = true
}

# ---------------------------------------------------------------- caches
# sccache (compile cache) and the nextest archive handed from test-build to the
# shards. Runners reach both through the instance role: no secrets anywhere.
resource "aws_s3_bucket" "sccache" {
  bucket        = "${var.prefix}-sccache-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}
resource "aws_s3_bucket_lifecycle_configuration" "sccache" {
  bucket = aws_s3_bucket.sccache.id
  rule {
    id     = "expire-unread"
    status = "Enabled"
    filter {}
    expiration { days = 14 }
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
  }
}
resource "aws_s3_bucket" "artifacts" {
  bucket        = "${var.prefix}-artifacts-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}
resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    id     = "expire-1d"
    status = "Enabled"
    filter {}
    expiration { days = 1 }
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
  }
}
resource "aws_s3_bucket_public_access_block" "caches" {
  for_each                = { sccache = aws_s3_bucket.sccache.id, artifacts = aws_s3_bucket.artifacts.id }
  bucket                  = each.value
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "runner_caches" {
  statement {
    sid       = "ListCacheBuckets"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [aws_s3_bucket.sccache.arn, aws_s3_bucket.artifacts.arn]
  }
  statement {
    sid       = "ReadWriteCacheObjects"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"]
    resources = ["${aws_s3_bucket.sccache.arn}/*", "${aws_s3_bucket.artifacts.arn}/*"]
  }
}
resource "aws_iam_policy" "runner_caches" {
  name   = "${var.prefix}-runner-caches"
  policy = data.aws_iam_policy_document.runner_caches.json
}

# ---------------------------------------------------------------- AMI pointer
# Ubuntu 24.04 arm64 from Canonical's public parameter today; the Packer-built
# runner AMI (templates/packer) overwrites this parameter, no Terraform change.
data "aws_ssm_parameter" "ubuntu_noble_arm64" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
}
locals { runner_ami_param_name = "/${var.prefix}/ami/runner-arm64" }
resource "aws_ssm_parameter" "runner_ami_arm64" {
  name      = local.runner_ami_param_name
  type      = "String"
  data_type = "aws:ec2:image"
  value     = data.aws_ssm_parameter.ubuntu_noble_arm64.value
  lifecycle { ignore_changes = [value] } # Packer owns it after the first apply
}

# ---------------------------------------------------------------- runners
locals {
  runner_config_files = {
    for f in fileset("${path.module}/templates/runner-configs", "*.yaml") :
    trimsuffix(f, ".yaml") => yamldecode(templatefile("${path.module}/templates/runner-configs/${f}", {
      github_org       = var.github_org
      sccache_bucket   = aws_s3_bucket.sccache.id
      artifacts_bucket = aws_s3_bucket.artifacts.id
      aws_region       = var.aws_region
      heavy_max        = var.heavy_max
      heavy_od_max     = var.heavy_od_max
      light_max        = var.light_max
    }))
  }
  multi_runner_config = {
    for k, v in local.runner_config_files : k => merge(v, {
      runner_config = merge(v.runner_config, {
        vpc_id     = module.vpc.vpc_id
        subnet_ids = module.vpc.public_subnets
        # ARN built as a string so plan can count resources (the module's own example does the same).
        ami                                 = { id_ssm_parameter_arn = "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${local.runner_ami_param_name}" }
        userdata_template                   = "${path.module}/templates/user-data.sh"
        runner_iam_role_managed_policy_arns = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/${var.prefix}-runner-caches"] # string form: see ami comment
      })
    })
  }
}

resource "random_id" "webhook_secret" { byte_length = 20 }

module "runners" {
  source     = "github-aws-runners/github-runner/aws//modules/multi-runner"
  version    = "8.1.0"
  depends_on = [aws_iam_policy.runner_caches]

  prefix     = var.prefix
  aws_region = var.aws_region
  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.public_subnets

  multi_runner_config           = local.multi_runner_config
  associate_public_ipv4_address = true

  # Release artifacts for the module's Lambdas (lambdas/, v8.1.0). Re-download on upgrade.
  webhook_lambda_zip                = "${path.module}/lambdas/webhook.zip"
  runners_lambda_zip                = "${path.module}/lambdas/runners.zip"
  runner_binaries_syncer_lambda_zip = "${path.module}/lambdas/runner-binaries-syncer.zip"

  github_app = {
    id             = var.github_app.id
    key_base64     = var.github_app.key_base64
    webhook_secret = random_id.webhook_secret.hex
  }

  eventbridge = {
    enable        = true
    accept_events = ["workflow_job"]
  }

  # Spot interruption notices -> CloudWatch metric, so we can see the rate.
  instance_termination_watcher = {
    enable   = true
    zip      = "${path.module}/lambdas/termination-watcher.zip"
    features = { enable_spot_termination_handler = true, enable_spot_termination_notification_watcher = true }
  }

  pool_lambda_reserved_concurrent_executions = -1 # see runner-configs: Lambda quota 10 on a new account
  runners_scale_up_lambda_timeout            = 60
  runners_scale_down_lambda_timeout          = 60
  log_class                                  = "STANDARD"
  tags                                       = { Project = "trenchers-ci" }
}

# Points the GitHub App's webhook at the API Gateway endpoint and sets the secret.
module "webhook_github_app" {
  source     = "github-aws-runners/github-runner/aws//modules/webhook-github-app"
  version    = "8.1.0"
  depends_on = [module.runners]

  github_app = {
    id             = var.github_app.id
    key_base64     = var.github_app.key_base64
    webhook_secret = random_id.webhook_secret.hex
  }
  webhook_endpoint = module.runners.webhook.endpoint
}
