# Request to the AWS administrator: allow Amazon Bedrock for the ClaimSense user

**Summary.** Re-tested on 2026-12-27 in **us-east-1**, as you advised. Bedrock is still denied. One thing is missing: an **Allow for `bedrock:InvokeModel`** on the IAM user below. Nothing else about hosting ClaimSense on AWS is blocked, because the server was deployed and torn down successfully with the permissions the account already has. The inline policy to add is in the next section, ready to paste.

IAM user: `ik_projectup_earaug_26cohort_g15`. Groups: `NL_DND_ik_adgenai_mar24cohort`, `NL_DND_DenySpotInstance`, `NL_DND_IK_SageMaker_Policy`, `NL_DND_SSO`. No permissions boundary.

## What was tried and what AWS returned (us-east-1)

| Call | Result |
|---|---|
| `bedrock-runtime:Converse` on Claude Haiku 4.5 (`us.anthropic.claude-haiku-4-5-20251001-v1:0`, the project default) | `AccessDeniedException` |
| Same on Claude Sonnet 4.5, Amazon Nova Pro / Lite / Micro / Nova 2 Lite, Llama 3.3 70B, Llama 4 Maverick, DeepSeek R1, Qwen3 Next 80B | `AccessDeniedException` |
| `bedrock:ListFoundationModels`, `bedrock:ListInferenceProfiles` | `AccessDeniedException` |
| Amazon Nova Premier, older Claude 3.x and Sonnet 4 ids | `ResourceNotFoundException` (not available under those ids in this Region; it is not a permission problem) |

Exact error for Haiku (request id `b0b12c92-a26e-4c08-b76d-71e5ac6469b2`):

> User: arn:aws:iam::ACCOUNT_ID:user/ik_projectup_earaug_26cohort_g15 is not authorized to perform: bedrock:InvokeModel on resource: arn:aws:bedrock:us-east-1:ACCOUNT_ID:inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0 because **no identity-based policy allows** the bedrock:InvokeModel action

For Nova Lite (request id `587964af-f79e-419c-beea-5058539a7217`) the resource is `arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-lite-v1:0`, with the same reason.

**What this tells you.** "No identity-based policy allows" means a missing Allow. It is not an explicit deny, and it is not a service control policy (those say so in the message). I read all five policies on the user and its four groups, and none has any Bedrock statement. The IAM policy simulator agrees: `implicitDeny` for `bedrock:InvokeModel`. So the Allow has to be added to this user, or to one of its groups. If it was added somewhere else, such as another user or a role, it does not reach this user.

## The fix: inline policy to add

IAM console: **Users, ik_projectup_earaug_26cohort_g15, Add permissions, Create inline policy, JSON.** Replace `ACCOUNT_ID` with the 12-digit account number. The same JSON is in `deploy/aws/iam/`.

**Option A: the one model the project uses (least privilege, about 515 characters, fits a user inline policy).** File: `deployer-bedrock-policy.json`.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeClaimSenseModel",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
      "Resource": [
        "arn:aws:bedrock:*::foundation-model/anthropic.claude-haiku-4-5-*",
        "arn:aws:bedrock:*:ACCOUNT_ID:inference-profile/us.anthropic.claude-haiku-4-5-*"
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

**Option B: any Bedrock model, called from us-east-1 (use this if Haiku turns out not to be enabled and we need to try Nova, Llama, Qwen, DeepSeek and so on).** File: `deployer-bedrock-policy-any-model.json`.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeAnyBedrockModelFromUsEast1",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
      "Resource": [
        "arn:aws:bedrock:*::foundation-model/*",
        "arn:aws:bedrock:*:ACCOUNT_ID:inference-profile/*"
      ],
      "Condition": {"StringEquals": {"aws:RequestedRegion": "us-east-1"}}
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

Both fit as a user inline policy (the limit is 2,048 characters of non-whitespace text). Option B is broader: it lets this user call any model, so scope it down once a model is chosen.

## Things that can still block it after the permission is added

1. **Model enablement.** Anthropic models usually need a one-time use-case form per account (Bedrock console, model catalog or playground, first use). A third-party model may also need a Marketplace subscription, depending on how the account is set up. The user cannot do this without extra Bedrock and Marketplace permissions, so the admin may need to do it once. The message to look for is `AccessDeniedException` mentioning a model-access or Marketplace subscription, not "no identity-based policy".
2. **A Region restriction in the organization.** The `us.` profiles (including Haiku 4.5) send requests to other US Regions, such as us-east-2 and us-west-2, as well as us-east-1. If a service control policy allows only us-east-1, they fail with "explicit deny in a service control policy". Either allow Bedrock in those Regions, or tell us. As a fallback we can use an in-Region model such as `amazon.nova-lite-v1:0`, which needs only us-east-1.
3. **Model not offered in us-east-1.** Some of the models on the original list are not available under the ids we tried (Nova Premier returned `ResourceNotFoundException`). If you know which ids your account can use, tell us the exact id.
4. **The server's own role.** The deployment creates a second identity, the EC2 role `claimsense-server`, which carries its own inline Bedrock policy (`deploy/aws/iam/bedrock-invoke-policy.json`, created by the runbook). The user's policy does not give the server access. If your organization restricts roles with a permissions boundary or service control policy, it must allow `bedrock:InvokeModel` for that role too.

## Hosting on AWS: what is already confirmed

The stack was deployed on 2026-12-27 to **us-east-1** with the permissions this account already has, then fully torn down. No further permission is needed for the hosting itself, so the earlier deployer policy (`deployer-policy.json`) is not required for this account.

- **Server:** one `t2.medium` (4 GB), Ubuntu 24.04, 30 GB gp3 disk, on the default VPC. `t3.medium` is not on the cohort's allowed list. Anything under 4 GB runs out of memory building the console.
- **Network:** one security group allowing inbound 80 and 443 only, and one Elastic IP. No SSH.
- **Identity:** an IAM role and instance profile, `claimsense-server`, with the Session Manager managed policy (`AmazonSSMManagedInstanceCore`) and the Bedrock inline policy above. The metadata option `HttpPutResponseHopLimit=2` lets containers use the role.
- **Access and delivery:** Systems Manager Run Command, and a temporary private S3 bucket for the code bundle, deleted afterwards.
- **Outbound:** the server needs internet access to Docker Hub, Docker's apt repository, GitHub and Let's Encrypt, and, once Bedrock works, to `bedrock-runtime.us-east-1.amazonaws.com`.
- **Result:** the images built on the server, Let's Encrypt issued a certificate for a `nip.io` address, and all 20 demo claims were triaged through the API with the offline brain. Only the Bedrock call was missing.
- **Cost:** the server, disk and Elastic IP are billed while they exist. Teardown removes them. Bedrock charges per token and a full live check of the 175-case golden set is expected to cost a few tens of cents.

## What we need back

1. Confirmation that an Allow was added to this user or one of its groups, and which of Option A or B.
2. If model enablement or a Marketplace subscription is needed, that it was done, and the model id that works in us-east-1.
3. Whether a service control policy limits Regions.

We will then rerun `python agent/tools/bedrock_check.py` and redeploy.
