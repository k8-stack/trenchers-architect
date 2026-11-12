variable "aws_region" {
  type    = string
  default = "us-west-2" # Graviton Spot ~30-50% cheaper than us-east-1 on 2026-11-12
}
variable "aws_profile" {
  type    = string
  default = "harvation_github"
}
variable "prefix" {
  type    = string
  default = "trenchers-ci"
}
variable "github_org" {
  type    = string
  default = "TrenchersAI"
}
variable "github_app" {
  description = "GitHub App 'trenchers-aws-runners' (org TrenchersAI): id + base64 private key."
  type = object({
    id         = string
    key_base64 = string
  })
  sensitive = true
}
variable "vpc_cidr" {
  type    = string
  default = "10.64.0.0/16"
}
variable "heavy_max" {
  description = "Max concurrent heavy Spot runners (16 vCPU each). 30 x 16 = 480 of the 512 Spot vCPU quota."
  type        = number
  default     = 30
}
variable "heavy_od_max" {
  description = "Max concurrent heavy on-demand runners (trunk/promotion/image builds). 6 x 16 = 96 of 128."
  type        = number
  default     = 6
}
variable "light_max" {
  type    = number
  default = 12
}
