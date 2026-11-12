terraform {
  required_version = ">= 1.6"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 6.0" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # State: local for the first apply; move to the S3 backend (bucket created by
  # this stack) right after. See README "State".
}
