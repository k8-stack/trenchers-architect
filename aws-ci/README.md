# AWS CI runners (ephemeral EC2, scale to zero)

Replaces the Azure CI cluster (`trenchers-ci-aks`) and the GitHub-hosted
`linux-arm64-16core` pool. Decision 2026-11-12. Account HarvationLabs
561366510270, region us-west-2, credit: AWS Activate Founders $1,000 to 2028-10-31.

## How it works

`workflow_job` webhook -> API Gateway -> Lambda -> SQS -> scale-up Lambda launches
ONE EC2 instance per queued job (Spot first) -> runner registers as an org
ephemeral runner, runs that job, terminates. Scale-down Lambda sweeps every 5 min.
Idle cost is a few dollars a month. Module: github-aws-runners/github-runner/aws 8.1.0.

| runs-on label | Instances | Max | Used by |
|---|---|---|---|
| `aws-arm64-16core` | m7g/m8g/c7g/r7g/m6gd .4xlarge Spot, OD failover | `heavy_max` (30) | CI_RUNNER, DEFAULT_RUNNER, TASK_CI_RUNNER |
| `aws-arm64-16core-od` | m7g/m8g/c7g .4xlarge on-demand | `heavy_od_max` (6) | TRUNK_RUNNER, BUILD_RUNNER_ARM |
| `aws-arm64-light` | t4g.medium/large, c7g.large Spot; 2 warm 06-18Z Mon-Sat | `light_max` (12) | LIGHT_RUNNER |

Caches: S3 `trenchers-ci-sccache-*` (sccache, 14 d) and `trenchers-ci-artifacts-*`
(nextest archive, 1 d) via the instance role. No secrets on runners. SSM Session
Manager for debugging, no SSH, inbound closed.

## Apply

```bash
cp terraform.tfvars.example terraform.tfvars   # GitHub App id + base64 pem
tofu init && tofu plan -out plan && tofu apply plan
```
The `webhook_github_app` module sets the App's webhook URL + secret itself.
Quotas (us-west-2): Spot standard vCPU 512 and On-Demand standard 128 requested
2026-11-12 (ids 8c860ab6…, ea27cc38…); until granted the fleet is capped at 32 vCPU each.

## Cut-over (solana-terminal repo variables)

`CI_RUNNER`=`DEFAULT_RUNNER`=`TASK_CI_RUNNER`=`aws-arm64-16core`;
`TRUNK_RUNNER`=`BUILD_RUNNER_ARM`=`aws-arm64-16core-od`; `LIGHT_RUNNER`=`aws-arm64-light`.
ci.yml: accept `SCCACHE_BUCKET`/`SCCACHE_REGION` beside the Azure vars; archive to S3.
Then GitHub `linux-arm64-16core` max runners -> 2 (fallback), later 0.

## Phase 2

Packer AMI (Ubuntu 24.04 arm64 + docker, runner, pinned Rust, mold, nextest,
sccache, redis-cli, pre-pulled postgres/redis images) writes
`/trenchers-ci/ami/runner-arm64`; remove `userdata_pre_install` blocks.
Tear down Azure: AKS, ACR `trenchersci`, storage `trenchersciblob`, LB.

## State

First apply uses local state. Move it to S3 afterwards (bucket + DynamoDB lock),
then commit the backend block.
