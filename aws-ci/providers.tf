provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile
  default_tags {
    tags = { Project = "trenchers-ci", ManagedBy = "opentofu", Stack = var.prefix }
  }
}
