# Deploy ClaimSense on AWS with Bedrock

One small server runs the console, the API and a front door that handles HTTPS. The agent runs on that same server and calls Amazon Bedrock using the server's own IAM role, so no AWS keys are stored anywhere.

```
internet ──443──> Caddy (HTTPS) ──> console (Next.js) ──> API (Python, private) ──> /data (keys, audit log, results)
                                                              ^
                  agent (on demand) ──────────────────────────┘      agent ──> Amazon Bedrock (instance role)
```

**Status of these files:** the compose file, the JSON policies and the shell scripts were checked for syntax on a laptop. Nothing here has been run on AWS, and the images have not been built from these files. Treat the first deploy as a trial, and read "If something fails" at the end.

**What you need first** (ask your AWS administrator if your account does not allow these): create EC2 instances, security groups and Elastic IPs; create IAM roles and instance profiles; and use Bedrock model access. Without them, steps 2 to 5 fail with `AccessDenied`.

## Choices to make once

| Choice | Recommendation |
|---|---|
| Region | Use one Region for the server and for Bedrock, for example `us-east-1`. The model must be enabled for your account in it. |
| Server size | `t3.medium` (4 GB). The console build runs out of memory on 2 GB. Check current pricing for your Region. Stop the instance when you are not using it. |
| Address | A domain you own is best: point an `A` record at the server's Elastic IP. With no domain, `<ip with dashes>.nip.io` works (for example `203-0-113-10.nip.io`) but its certificates are shared with everyone else using nip.io and can hit Let's Encrypt rate limits. |
| Real data | These are synthetic claims. Do not load real claimant data until you have reviewed access, retention and the Bedrock data terms for your organisation. |

HTTPS is required: the console's sign-in cookie is `Secure`, so over plain HTTP sign-in appears to work and then does not stick.

## 1. Turn on the Bedrock model (AWS console, once)

1. Open **Amazon Bedrock** in your Region. If the console asks, request access to the Anthropic model, which can include a short use-case form.
2. Find the exact model ID or inference profile you can use. The default in this repo is `us.anthropic.claude-haiku-4-5-20251001-v1:0`. If yours differs, set `CLAIMSENSE_BEDROCK_MODEL` in step 7 and edit the two `Resource` lines in `iam/bedrock-invoke-policy.json` to match.

## 2. Create the server's role (PowerShell, from the repo root)

The role lets the server call Bedrock for that one model and nothing else, and lets you open a shell with Session Manager, so no SSH port is needed.

```powershell
$REGION  = "us-east-1"
$ACCOUNT = aws sts get-caller-identity --query Account --output text

# The policy file has a placeholder for your account ID. The filled-in copy is git-ignored.
(Get-Content deploy/aws/iam/bedrock-invoke-policy.json -Raw).Replace("ACCOUNT_ID", $ACCOUNT) | Set-Content deploy/aws/iam/bedrock-invoke-policy.rendered.json -Encoding ascii

aws iam create-role --role-name claimsense-server --assume-role-policy-document file://deploy/aws/iam/ec2-trust-policy.json
aws iam put-role-policy --role-name claimsense-server --policy-name bedrock-invoke --policy-document file://deploy/aws/iam/bedrock-invoke-policy.rendered.json
aws iam attach-role-policy --role-name claimsense-server --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam create-instance-profile --instance-profile-name claimsense-server
aws iam add-role-to-instance-profile --instance-profile-name claimsense-server --role-name claimsense-server
```

## 3. Create the firewall rule

Only HTTP and HTTPS are open. There is no SSH.

```powershell
$VPC = aws ec2 describe-vpcs --region $REGION --filters Name=isDefault,Values=true --query "Vpcs[0].VpcId" --output text
$SG  = aws ec2 create-security-group --region $REGION --group-name claimsense-web --description "ClaimSense HTTP and HTTPS" --vpc-id $VPC --query GroupId --output text
aws ec2 authorize-security-group-ingress --region $REGION --group-id $SG --protocol tcp --port 80  --cidr 0.0.0.0/0
aws ec2 authorize-security-group-ingress --region $REGION --group-id $SG --protocol tcp --port 443 --cidr 0.0.0.0/0
```

## 4. Launch the server

`HttpPutResponseHopLimit=2` matters: without it, containers cannot reach the instance role and Bedrock calls fail with a "no credentials" error.

```powershell
$AMI = aws ssm get-parameter --region $REGION --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id --query Parameter.Value --output text

$INSTANCE = aws ec2 run-instances --region $REGION --image-id $AMI --instance-type t3.medium --iam-instance-profile Name=claimsense-server --security-group-ids $SG --metadata-options "HttpTokens=required,HttpPutResponseHopLimit=2,HttpEndpoint=enabled" --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=30,VolumeType=gp3}" --user-data file://deploy/aws/ec2-user-data.sh --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=claimsense}]" --query "Instances[0].InstanceId" --output text
$INSTANCE
```

A fresh instance cannot use a new instance profile for a minute or two. If the command says the profile is invalid, wait a minute and run it again.

## 5. Give it a fixed address

```powershell
$ALLOC = aws ec2 allocate-address --region $REGION --domain vpc --query AllocationId --output text
aws ec2 wait instance-running --region $REGION --instance-ids $INSTANCE
aws ec2 associate-address --region $REGION --instance-id $INSTANCE --allocation-id $ALLOC
$IP = aws ec2 describe-addresses --region $REGION --allocation-ids $ALLOC --query "Addresses[0].PublicIp" --output text
$IP
"or, with no domain:  $($IP.Replace('.', '-')).nip.io"
```

With a domain, create the `A` record now and wait for it to resolve. Keep the `$ALLOC` and `$INSTANCE` values for the cleanup section.

## 6. Open a shell on the server

Use the AWS console: **EC2 → Instances → select claimsense → Connect → Session Manager → Connect**. This needs no extra software. (It works once the server has finished booting, about two minutes; the bootstrap is done when `/var/lib/claimsense-bootstrap-done` exists.)

Everything from here runs **on the server** in bash.

```bash
sudo -iu ubuntu
ls /var/lib/claimsense-bootstrap-done && docker --version && docker compose version
```

Get the code. The repository is private, so when git asks for a password, paste a fine-grained GitHub token that has **read-only Contents access to this one repository**, and nothing else.

```bash
git clone https://github.com/a4jthomas/fde-case-study-claimsense.git
cd fde-case-study-claimsense
```

## 7. Configure and start

```bash
cp deploy/aws/.env.example deploy/aws/.env
nano deploy/aws/.env        # set SITE_ADDRESS, ACME_EMAIL, AWS_DEFAULT_REGION, CLAIMSENSE_BEDROCK_MODEL

docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env up -d --build
docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env ps
```

The first build takes several minutes. When `ps` shows `api` as healthy and `caddy` running, open `https://<SITE_ADDRESS>` in a browser. The certificate is issued on the first visit and takes a few seconds.

To avoid typing the long prefix, run this once per shell:

```bash
dc() { docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env "$@"; }
```

## 8. Get your keys and sign in

On first start the API creates **demo** keys (`alice`, `bob`, `lead`, and agent keys for `alice` and `bob`) and prints them once in its log. Only their hashes are stored afterwards.

```bash
dc logs api | grep CLAIMSENSE_API_KEY
```

Copy them somewhere safe, then sign in to the console with the `LEAD` key. The agent only has keys for `alice` and `bob`, so mint an agent key for each other adjuster (carol, david and eve have claims) and save each one as it is printed:

```bash
for a in carol david eve; do dc exec api python -m claimsense_api.keys --adjuster $a --role agent --keys-file /data/keys.json; done
```

The API reads its key file at start, so restart it after minting: `dc restart api`.

## 9. Check Bedrock, then triage

First prove the role works and the model answers. This pings the model and, if it answers, runs the 175-case golden gate live (a few tens of cents):

```bash
dc run --rm --entrypoint python agent agent/tools/bedrock_check.py
```

Pass is `LIVE GATE: PASS`. Exit code 2 means the model could not be reached (Region, model ID, or permissions); the message says which.

Triage one claim through the API with Bedrock, then all of them:

```bash
read -rs -p "agent key for alice: " CLAIMSENSE_API_KEY; export CLAIMSENSE_API_KEY; echo
dc run --rm -e CLAIMSENSE_API_KEY agent run --claim CLM-2024-1800 --brain bedrock --api --write
unset CLAIMSENSE_API_KEY
```

For all claims, put one `adjuster=agent-key` per line in `deploy/aws/agent-keys.env`, lock the file, and run the script:

```bash
nano deploy/aws/agent-keys.env && chmod 600 deploy/aws/agent-keys.env
bash deploy/aws/triage-all.sh
```

Reload the console as `lead`: all 20 claims should show a recommendation. The script ends by verifying the agent's audit chain.

## Operating it

| Task | Command (on the server, from the repo folder) |
|---|---|
| Logs | `dc logs -f api web caddy` |
| Update to the latest code | `git pull && dc up -d --build` |
| Restart one service | `dc restart api` |
| Who did what (agent) | `dc run --rm agent audit tail -n 20` and `dc run --rm agent audit verify` |
| Who did what (API) | `dc exec api tail -n 20 /data/audit.jsonl` |
| Back up the data | `docker run --rm -v claimsense_claimsense-data:/data -v "$PWD":/backup alpine tar czf /backup/claimsense-data-$(date +%F).tgz -C /data .` |
| Stop (keeps data) | `dc down` |

Back up `/data` before any update. It holds the key hashes, the API audit log and every recorded triage result, and it exists only on this server's disk. Copy the backups off the server.

## Security notes

- **No AWS keys on the server.** The instance role supplies temporary credentials. Do not put an `aws.env` file, access keys or `~/.aws` credentials on the server or in an image.
- **The API is private.** Only Caddy publishes ports. Do not add `ports:` to `api` or `web`.
- **Demo keys are for the demo.** For real use, mint a key per person, and remove the demo seats from `/data/keys.json` (then `dc restart api`).
- **One server.** The API keeps state in files. Running two copies would split the audit log and results.
- **Only Bedrock drafts text.** The verdict, queue and amount still come from the rules, and the citation tripwire still applies. The model sees claim text, which is why the default brain is the offline mock.

## If something fails

| Symptom | Likely cause and fix |
|---|---|
| `AccessDenied` on `aws iam`, `aws ec2` or Bedrock | Your AWS user lacks permission. Ask your administrator to grant it. |
| `bedrock_check.py` exits 2 with `ResourceNotFoundException` | The model ID does not exist for that Region or is not enabled. Re-check step 1. |
| `AccessDeniedException` on `InvokeModel` | The role policy's `Resource` lines do not match the model ID or inference profile you use. |
| `Unable to locate credentials` inside the agent container | The metadata hop limit is 1. Fix without relaunching: `aws ec2 modify-instance-metadata-options --region $REGION --instance-id $INSTANCE --http-put-response-hop-limit 2 --http-tokens required` |
| Browser shows a certificate error or no page | The domain does not point at the Elastic IP yet, port 80 or 443 is closed, or Let's Encrypt is rate-limiting (common with nip.io). Check `dc logs caddy`. |
| Sign-in loops back to the login page | You are on `http://` or a name Caddy has no certificate for. Use the `https://SITE_ADDRESS` exactly. |
| `web` build killed or `npm` out of memory | The server is too small. Use `t3.medium` or larger. |
| `docker: permission denied` | Log out of the shell and back in after the bootstrap, or prefix commands with `sudo`. |

## Clean up (stops all charges for these resources)

On the server, back up `/data` first if you want it. Then, from your laptop:

```powershell
aws ec2 terminate-instances --region $REGION --instance-ids $INSTANCE
aws ec2 wait instance-terminated --region $REGION --instance-ids $INSTANCE
aws ec2 release-address --region $REGION --allocation-id $ALLOC
aws ec2 delete-security-group --region $REGION --group-id $SG
aws iam remove-role-from-instance-profile --instance-profile-name claimsense-server --role-name claimsense-server
aws iam delete-instance-profile --instance-profile-name claimsense-server
aws iam delete-role-policy --role-name claimsense-server --policy-name bedrock-invoke
aws iam detach-role-policy --role-name claimsense-server --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam delete-role --role-name claimsense-server
```

Terminating the instance deletes its disk and everything in `/data`.
