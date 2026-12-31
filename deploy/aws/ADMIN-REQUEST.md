# AWS administrator note: Bedrock status for ClaimSense

**Status on 2026-12-29.** Amazon Nova Pro and Amazon Nova Lite work for the ClaimSense IAM user (`ik_projectup_earaug_26cohort_g15`) in **us-east-1**, as you described. Nothing more is needed from you for the user's own access. Claude Haiku and Sonnet are restricted for this account, and Llama 3.3 70B is a legacy model that AWS no longer offers. The project now defaults to `amazon.nova-pro-v1:0`.

## What was tested (us-east-1)

| Model id | Result |
|---|---|
| `amazon.nova-pro-v1:0`, `amazon.nova-lite-v1:0` (in-Region) | Works |
| `us.amazon.nova-pro-v1:0`, `us.amazon.nova-lite-v1:0` (US inference profiles) | Works |
| `amazon.nova-micro-v1:0`, `us.amazon.nova-micro-v1:0` | Works |
| Claude Haiku 4.5, Claude Sonnet 4.5 | `AccessDeniedException` (restricted, as you said) |
| Earlier tries: Llama 3.3 70B and Llama 4 Maverick, DeepSeek R1, Qwen3 Next 80B | `AccessDeniedException` |
| `ListFoundationModels`, `ListInferenceProfiles` | `AccessDeniedException` (not needed: model ids are given directly) |

On Nova Pro and Nova Lite the full live quality gate passes: **175 of 175 cases, 73 of 73 adversarial** (the golden set has since grown to 214, and all 214 passed live on Nova Pro on 2026-12-30), and the wording evaluator passes on Nova Pro. Nova needed no model-access form or Marketplace subscription.

## What the user's permission looks like

For the record, and for any other user who needs the same access, this inline policy covers exactly the two models in use (file: `deploy/aws/iam/deployer-bedrock-policy.json`; replace nothing, there is no account placeholder because foundation-model ARNs have no account id):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeClaimSenseModels",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
      "Resource": [
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v1:0",
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-lite-v1:0"
      ]
    },
    {
      "Sid": "ReadModelCatalogue",
      "Effect": "Allow",
      "Action": [
        "bedrock:ListFoundationModels",
        "bedrock:GetFoundationModel",
        "bedrock:ListInferenceProfiles",
        "bedrock:GetInferenceProfile"
      ],
      "Resource": "*"
    }
  ]
}
```

A broader policy that allows any Bedrock model called from us-east-1 is in `deploy/aws/iam/deployer-bedrock-policy-any-model.json`, for trying other models.

## The one thing still worth checking: the server's own role

The deployment runs the agent on an EC2 server, which uses its own IAM role (`claimsense-server`), not the user's permissions. The runbook creates that role with its own inline policy, `deploy/aws/iam/bedrock-invoke-policy.json`, which has the same two Nova ARNs. That was tried on a real server on 2026-12-29 and works: the role called Amazon Nova Pro in us-east-1 and the live golden gate passed 175 of 175 ([evidence/16-aws-nova-deploy.txt](../../evidence/16-aws-nova-deploy.txt)). No permissions boundary or service control policy blocked it.

If your organization restricts roles with a permissions boundary or a service control policy, it must allow `bedrock:InvokeModel` for that role on those two models in us-east-1. If the server later returns `AccessDeniedException` on Bedrock, that is the place to look.

## Hosting on AWS: what is already confirmed

The stack was deployed on 2026-12-27 and 2026-12-29 (each torn down) and a third time on 2026-12-30, left running, to **us-east-1** with the permissions the account already has. No further permission is needed for the hosting itself.

- **Server:** one `t2.medium` (4 GB), Ubuntu 24.04, 30 GB gp3 disk, on the default VPC. `t3.medium` is not on the cohort's allowed list. Anything under 4 GB runs out of memory building the console.
- **Network:** one security group allowing inbound 80 and 443 only, and one Elastic IP. No SSH.
- **Identity:** an IAM role and instance profile, `claimsense-server`, with the Session Manager managed policy (`AmazonSSMManagedInstanceCore`) and the Bedrock inline policy. `HttpPutResponseHopLimit=2` lets containers use the role.
- **Access and delivery:** Systems Manager Run Command, and a temporary private S3 bucket for the code bundle, deleted afterwards.
- **Outbound:** the server needs internet access to Docker Hub, Docker's apt repository, GitHub and Let's Encrypt, and, for the model, `bedrock-runtime.us-east-1.amazonaws.com`.
- **Result:** the images built on the server, Let's Encrypt issued a certificate for a `nip.io` address, and all 20 demo claims were triaged through the API, with the offline brain the first time and with Amazon Nova Pro on Bedrock the second.
- **Cost:** the server, disk and Elastic IP are billed while they exist, and teardown removes them. Bedrock charges per token; the 214-case live gate on Nova costs well under a dollar. Nova's per-token rates were not confirmed from AWS's price page, so check them there.
