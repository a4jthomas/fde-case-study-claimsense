# Request to the AWS administrator: permissions to run ClaimSense with Bedrock

ClaimSense is a claims triage demo. The agent drafts its wording with a Claude model on Amazon Bedrock, and the whole stack runs on one small EC2 server. Calling Bedrock and launching that server both failed with permission errors for the IAM user below. This note lists what failed and the smallest permissions that would fix it.

Nothing in it has been applied. The two policies were checked with the IAM policy simulator only, so they have not been tried on a real launch or a real Bedrock call.

## What was tried and what AWS returned

Tested with the IAM user in the project's `aws.env` (member of the cohort group `NL_DND_ik_adgenai_mar24cohort`). Every call was read-only or an EC2 dry run, so nothing was created.

| Call | Region | Result | Cause |
|---|---|---|---|
| `bedrock:InvokeModel`, Claude Haiku 4.5 (`us.anthropic.claude-haiku-4-5-20251001-v1:0`, the project default) | us-east-1, us-east-2 | `AccessDeniedException` | The cohort policy has no Bedrock statement, so Bedrock is an implicit deny |
| `bedrock:InvokeModel`, Amazon Nova | us-east-1, us-east-2 | `AccessDeniedException` | Same |
| `bedrock:ListFoundationModels`, `ListInferenceProfiles` | us-east-1 | `AccessDeniedException` | Same |
| `bedrock:InvokeModel`, older Claude 3.x, Haiku 3.5, Titan, Llama | us-east-1 | `ResourceNotFoundException` (Titan in us-east-2: `ValidationException`) | Model ID not available or not enabled for the account. The permission check comes first, so this does not prove access |
| `ec2:DescribeInstances` | us-east-2 | `UnauthorizedOperation` | The cohort policy allows EC2 in us-east-1 only |
| `ssm:GetParameter` (Ubuntu AMI id) | us-east-2 | `AccessDenied` | Same Region limit. It works in us-east-1 |
| `ec2:RunInstances` dry run, `t3.medium` | us-east-1 | `UnauthorizedOperation` | The cohort policy allows only certain instance types, and `t3.medium` is not one of them |
| `ec2:RunInstances` dry run, `t2.medium` | us-east-1 | `DryRunOperation` (would succeed) | `t2.medium` is on the allowed list |
| `amplifygen3:ListApps` | us-east-1 | `AccessDenied` | No Amplify permission. Not needed for this project |

What the account already allows, so you do not need to grant it again: EC2 in us-east-1 for `t2.medium`, `t2.xlarge`, `t2.micro`, `m4.large`, `m4.xlarge` and the two `g4dn` types, with disks up to 100 GB; Systems Manager; IAM (role and instance-profile actions); and most other services in the cohort policy. Spot instances are denied for the group.

## What is needed

**1. Bedrock (required).** Attach [iam/deployer-bedrock-policy.json](iam/deployer-bedrock-policy.json) to the user or the cohort group. It allows invoking the Claude Haiku 4.5 models only (the foundation model and its US inference profile) and reading the model catalogue. It is about 520 characters, so it fits as a user inline policy (the limit is 2,048 characters of non-whitespace text per user).

Two things this policy cannot do for you:

- **Model access.** The model has to be enabled for the account in the Bedrock console. If a call still fails after the policy is attached, the model is probably not enabled, or the inference profile id differs. Read the exact id from the console.
- **Another model.** If you want a different model, change the two `Resource` lines to match it. Keep them narrow.

**2. Launching the server (only if the user may not already do it).** Attach [iam/deployer-policy.json](iam/deployer-policy.json). It allows, in us-east-1 only: EC2 launch, stop, terminate, tagging, security groups and Elastic IPs; reading the Ubuntu AMI id; opening a shell through Session Manager; creating and deleting one role and instance profile named `claimsense-server`; attaching only `AmazonSSMManagedInstanceCore` to it; and passing that role to EC2.

This policy is about 2,080 characters, which is over the per-user inline limit. Use a group inline policy (limit 5,120, shared with the cohort's existing one) or a customer-managed policy (limit 6,144).

**3. Server size (optional).** The runbook uses `t2.medium` (2 vCPU, 4 GB), which the account already allows. If you would prefer `t3.medium`, add it to the instance-type list in the cohort policy. Anything under 4 GB runs out of memory when the console is built.

## Before applying

- Replace `ACCOUNT_ID` in both files with the AWS account number.
- Review the privilege in policy 2. Its holder can put any permissions policy on the single role `claimsense-server` and pass it to a server. A permissions boundary on that role would narrow it. It cannot touch other roles, and it cannot attach `AdministratorAccess` or any managed policy other than the Session Manager one.
- Policy 1 alone is enough to run the live Bedrock check from a laptop (`python agent/tools/bedrock_check.py`). The server role created by the runbook has its own, separate Bedrock permission, in [iam/bedrock-invoke-policy.json](iam/bedrock-invoke-policy.json).

## How it was checked

Both policies were run through the IAM policy simulator with a placeholder account number:

- **Bedrock policy:** allows `InvokeModel` on the Haiku 4.5 inference profile and foundation model, and denies other models such as Nova.
- **Deployer policy:** allows the EC2 actions in us-east-1 and denies them in us-east-2; allows the IAM actions only on `claimsense-server` and denies another role; allows `PassRole` to EC2 and denies it to Lambda; allows attaching `AmazonSSMManagedInstanceCore` and denies `AdministratorAccess`; allows reading the AMI parameter and starting a Session Manager session.

The simulator does not model the existing cohort policy or its denies, so a real call can still be refused for a reason not listed here. Re-run the failing step and read the error.
