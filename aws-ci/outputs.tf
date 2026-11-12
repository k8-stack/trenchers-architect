output "webhook_endpoint" { value = module.runners.webhook.endpoint }
output "sccache_bucket" { value = aws_s3_bucket.sccache.id }
output "artifacts_bucket" { value = aws_s3_bucket.artifacts.id }
output "runner_ami_parameter" { value = aws_ssm_parameter.runner_ami_arm64.name }
output "vpc_id" { value = module.vpc.vpc_id }
output "public_subnets" { value = module.vpc.public_subnets }
