# Deploy ClaimSense on AWS with Bedrock

One small server runs the console, the API and a front door that handles HTTPS. The agent runs on that same server and calls Amazon Bedrock using the server's own IAM role, so no AWS keys are stored anywhere.

```
internet ──443──> Caddy (HTTPS) ──> console (Next.js) ──> API (Python, private) ──> /data (keys, audit log, results)
                                                              ^
                  agent (on demand) ──────────────────────────┘      agent ──> Amazon Bedrock (instance role)
```

**Status of these files:** deployed three times to a `t2.medium` in us-east-1. **The third is running now at https://54-210-33-139.nip.io** (launched 2026-12-30 evening US time, Amazon Nova Pro as the agent's default brain, observability on, 20 claims triaged, no Let's Encrypt contact email; checks in [evidence/19](../../evidence/19-aws-operational-check.txt)); tear it down with the clean-up section below when the client has finished. The first two deployments were each torn down (the second teardown on 2026-12-29 was checked: no instance, Elastic IP, security group, role, instance profile or bucket left). On 2026-12-29 the stack ran with the **Bedrock brain on Amazon Nova Pro, called from the server's own IAM role**: `bedrock_check.py` passed the live gate (175 of 175, adversarial 73 of 73), `triage-all.sh` triaged all 20 claims with an intact audit chain, and the observability add-on (step 10) ran beside it with all Prometheus targets up, 15 rules loaded and both Grafana dashboards provisioned ([evidence/16-aws-nova-deploy.txt](../../evidence/16-aws-nova-deploy.txt)). The Grafana port forward through Session Manager was also tried from a laptop and worked (it needs the plugin installed). **Not yet tried on a server:** a restore from backup and the code rollback. The first deploy, on 2026-12-27, used the **offline brain** (`BRAIN=mock`). The images built on the server, Let's Encrypt issued a certificate for a `nip.io` address, the console login page loaded over HTTPS, and `triage-all.sh` triaged all 20 demo claims through the API with an intact audit chain. On 2026-12-29 the account's Bedrock access started working for Amazon Nova Pro and Nova Lite in us-east-1: from a laptop the live golden gate passes 175 of 175 on both ([evidence/14-bedrock-nova-live.txt](../../evidence/14-bedrock-nova-live.txt)), Nova Pro is now the default model, and the second deploy confirmed the server's own IAM role can call it (see [ADMIN-REQUEST.md](ADMIN-REQUEST.md)). The code was delivered as a tarball through a temporary S3 bucket and Systems Manager Run Command instead of the GitHub token in step 6, because no one was at a shell. That first deploy found one bug, in `triage-all.sh` (it triaged only one claim), now fixed. Read "If something fails" at the end.

**What you need first** (ask your AWS administrator if your account does not allow these): create EC2 instances, security groups and Elastic IPs; create IAM roles and instance profiles; and use Bedrock model access. Without them, steps 2 to 5 fail with `AccessDenied`.

**Permissions:** two ready-made IAM policies are in [iam/](iam/), with a note to hand to your administrator in [ADMIN-REQUEST.md](ADMIN-REQUEST.md). See [Permissions needed](#permissions-needed) below. When this was tried with the cohort account that was available, Bedrock was denied and EC2 was limited to us-east-1 and a short list of instance types, so the choices below are set to fit that.

## Choices to make once

| Choice | Recommendation |
|---|---|
| Region | Use one Region for the server and for Bedrock. This runbook uses `us-east-1`, which is also the only Region the cohort account allows for EC2. The model must be enabled for your account in it. |
| Server size | `t2.medium` (4 GB). The console build runs out of memory on 2 GB. `t3.medium` is similar and cheaper, but the cohort account only allows the `t2` sizes (`t2.micro`, `t2.medium`, `t2.xlarge`) and a few `m4` ones, so use it only if your account allows it. Check current pricing for your Region. Stop the instance when you are not using it. |
| Disk | 30 GB gp3 (set in step 4). The cohort account caps volumes at 100 GB. |
| Address | A domain you own is best: point an `A` record at the server's Elastic IP. With no domain, `<ip with dashes>.nip.io` works (for example `203-0-113-10.nip.io`) but its certificates are shared with everyone else using nip.io and can hit Let's Encrypt rate limits. |
| Real data | These are synthetic claims. Do not load real claimant data until you have reviewed access, retention and the Bedrock data terms for your organisation. |

HTTPS is required: the console's sign-in cookie is `Secure`, so over plain HTTP sign-in appears to work and then does not stick.

## 1. Turn on the Bedrock model (AWS console, once)

1. Open **Amazon Bedrock** in your Region. If the console asks, request access to the Anthropic model, which can include a short use-case form.
2. Find the exact model ID you can use. The default in this repo is `amazon.nova-pro-v1:0`, called in-Region in us-east-1, which needs no cross-Region routing. It passed the live golden gate and the wording evaluator with the cohort account. `amazon.nova-lite-v1:0` also passes the gate. If yours differs, set `CLAIMSENSE_BEDROCK_MODEL` in step 7 and edit the two `Resource` lines in `iam/bedrock-invoke-policy.json` to match. Anthropic models were restricted for the cohort account.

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

$INSTANCE = aws ec2 run-instances --region $REGION --image-id $AMI --instance-type t2.medium --iam-instance-profile Name=claimsense-server --security-group-ids $SG --metadata-options "HttpTokens=required,HttpPutResponseHopLimit=2,HttpEndpoint=enabled" --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=30,VolumeType=gp3}" --user-data file://deploy/aws/ec2-user-data.sh --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=claimsense}]" --query "Instances[0].InstanceId" --output text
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

**No shell, or no token? Deliver the code another way.** The 2026-12-27 deploy did this without opening a shell: `git archive --format=tar.gz -o claimsense.tar.gz HEAD` on your laptop (only committed files, so no secrets), upload it to a private S3 bucket with public access blocked, make a short-lived presigned download link, then run the setup on the server with Systems Manager Run Command (`aws ssm send-command --document-name AWS-RunShellScript`): `curl` the link, unpack into `/home/ubuntu/claimsense`, copy `deploy/aws/.env.example` to `deploy/aws/.env` and set `SITE_ADDRESS`, then start the stack in the background so the command does not time out. Two things to know when scripting it: Run Command uses `sh`, not `bash`, so bash-only syntax such as `${var^^}` fails; and give each `docker compose run` inside a loop `</dev/null`, as `triage-all.sh` now does, or it swallows the loop's input. The presigned link and the bucket are the only extras; delete the bucket in the clean-up below.

## 7. Configure and start

```bash
cp deploy/aws/.env.example deploy/aws/.env
nano deploy/aws/.env        # set SITE_ADDRESS, AWS_DEFAULT_REGION, CLAIMSENSE_BEDROCK_MODEL (default amazon.nova-pro-v1:0)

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

Copy them somewhere safe, then sign in to the console with the `LEAD` key. The agent only has keys for `alice` and `bob`, so mint an agent key for each other adjuster (carol, david and eve have claims) and save each one as it is printed (`add-user` also writes an audit line to `/data/key-admin-audit.jsonl`):

```bash
for a in carol david eve; do dc exec api python -m claimsense_api.keys add-user --adjuster $a --role agent --keys-file /data/keys.json; done
```

The API reads its key file at start, so restart it after minting: `dc restart api`.

## 9. Check Bedrock, then triage

First prove the role works and the model answers. This pings the model and, if it answers, runs the 214-case golden gate live (a few tens of cents):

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

To triage with the offline brain instead (no model calls, which is how the 2026-12-27 deploy was tested), run `BRAIN=mock bash deploy/aws/triage-all.sh`.

Reload the console as `lead`: all 20 claims should show a recommendation. The script ends by verifying the agent's audit chain.

## 10. Turn on observability (optional)

Adds Prometheus, Grafana and the agent exporter to the same server, with the two Grafana dashboards (operations and the per-claim drill-down) and the alert rules. It is opt-in: without `--profile observability` nothing changes. **Nothing is exposed to the internet:** Prometheus and Grafana listen on the server's own `127.0.0.1` only, and the exporter publishes no port at all (its JSON routes carry claim ids with no login). You reach Grafana through a Session Manager port forward.

On the server, from the repo folder (after step 8, so the API is running):

```bash
python3 observability/setup.py --aws        # makes the Grafana password and a read-only observer key, then restarts the API
dc --profile observability up -d --build
dc --profile observability ps
```

`setup.py` writes two secrets under `observability/secrets/` (git-ignored, on the server only) and never prints them. The first start downloads the Grafana Infinity plugin from grafana.com, so the server needs internet.

Read the Grafana password on the server: `cat observability/secrets/grafana/admin-password`. Then, from your laptop (needs the [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html) for the AWS CLI), forward the port and open <http://localhost:3300> (user `admin`):

```powershell
aws ssm start-session --region $REGION --target $INSTANCE --document-name AWS-StartPortForwardingSession --parameters "portNumber=3300,localPortNumber=3300"
```

For Prometheus, forward `9090` the same way. The agent dashboards fill in as agents run: `BRAIN=mock bash deploy/aws/triage-all.sh` is a quick way to put data on them.

What to know:

- **Memory.** `t2.medium` has 4 GB. The console build is the heaviest step, so start observability after step 7, and check `free -m`. If the server runs short, stop it (`dc --profile observability stop prometheus grafana agent-exporter`) or move to a larger size that your account allows.
- **Where the data lives.** Prometheus keeps up to 30 days and at most 4 GB on the server's disk, and Grafana keeps its state in a volume. Terminating the instance deletes both.
- **Alerts** only show in Prometheus and Grafana. Nothing sends an email or a page.
- **Cost figures** in the dashboard are estimates, and a model with no price in `agent/src/claimsense_agent/model_prices.json` (Amazon Nova, for example) shows as unpriced.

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
| Observability up / down | `dc --profile observability up -d` / `dc --profile observability stop prometheus grafana agent-exporter` |

Back up `/data` before any update. It holds the key hashes, the API audit log and every recorded triage result, and it exists only on this server's disk. Copy the backups off the server.

## Security notes

- **No AWS keys on the server.** The instance role supplies temporary credentials. Do not put an `aws.env` file, access keys or `~/.aws` credentials on the server or in an image.
- **The API is private.** Only Caddy publishes ports. Do not add `ports:` to `api` or `web`.
- **Demo keys are for the demo.** For real use, `add-user` a key per person, then `revoke` the demo seats (`dc exec api python -m claimsense_api.keys revoke --adjuster alice --keys-file /data/keys.json`, and the same for `bob` and, last, `lead`), then `dc restart api`. See the handover runbook, section 5.
- **Observability stays private.** Prometheus and Grafana publish on `127.0.0.1` only and the exporter publishes nothing. Do not change those to a public port: the exporter's routes carry claim ids with no login, and Grafana would then be an internet-facing admin page. A test checks the compose file.
- **One server.** The API keeps state in files. Running two copies would split the audit log and results.
- **Only Bedrock drafts text.** The verdict, queue and amount still come from the rules, and the citation tripwire still applies. The model sees claim text, which is why the default brain is the offline mock.

## Permissions needed

Your AWS user needs these to follow the steps above. Two policies are provided in [iam/](iam/). Replace `ACCOUNT_ID` with your account number before applying either one, and send [ADMIN-REQUEST.md](ADMIN-REQUEST.md) to whoever manages the account.

| Policy file | Gives | Needed when |
|---|---|---|
| [iam/deployer-bedrock-policy.json](iam/deployer-bedrock-policy.json) | Invoke Amazon Nova Pro and Nova Lite on Bedrock and read the model catalogue | Your user has no Bedrock access, as with the cohort account. Required to run `bedrock_check.py` from your laptop |
| [iam/deployer-bedrock-policy-any-model.json](iam/deployer-bedrock-policy-any-model.json) | The same, but for any Bedrock model called from us-east-1 | You need to try other models (Claude, Llama, Qwen, DeepSeek). Broader, so narrow it once a model is chosen |
| [iam/deployer-policy.json](iam/deployer-policy.json) | Everything in steps 2 to 6 in `us-east-1`: EC2, security group, Elastic IP, the `claimsense-server` role and profile, the AMI lookup and Session Manager | Your user cannot already create these. The cohort account allows most of it already |

Size limits: each Bedrock policy is about 520 to 530 characters and fits as a user inline policy (2,048 characters). The deployer policy is about 2,150, so use a group inline policy (5,120, shared with the group's existing one) or a customer-managed policy (6,144).

The deployer policy lets its holder put any permissions on the one role `claimsense-server` and pass it to a server, so give it only to someone you trust with that. A permissions boundary on the role narrows it. It cannot touch other roles or attach `AdministratorAccess`.

These were checked with the IAM policy simulator only. They have not been applied to a real account, so a real call can still be refused for a reason the simulator cannot see, such as an existing deny. The server's own role policy, [iam/bedrock-invoke-policy.json](iam/bedrock-invoke-policy.json), is separate and is created in step 2.

## If something fails

| Symptom | Likely cause and fix |
|---|---|
| `AccessDenied` on `aws iam`, `aws ec2` or Bedrock | Your AWS user lacks permission. Ask your administrator to grant it. |
| `bedrock_check.py` exits 2 with `ResourceNotFoundException` | The model ID does not exist for that Region or is not enabled. Re-check step 1. |
| `AccessDeniedException` on `InvokeModel` | The role policy's `Resource` lines do not match the model ID or inference profile you use. |
| `Unable to locate credentials` inside the agent container | The metadata hop limit is 1. Fix without relaunching: `aws ec2 modify-instance-metadata-options --region $REGION --instance-id $INSTANCE --http-put-response-hop-limit 2 --http-tokens required` |
| Browser shows a certificate error or no page | The domain does not point at the Elastic IP yet, port 80 or 443 is closed, or Let's Encrypt is rate-limiting (common with nip.io). Check `dc logs caddy`. |
| Sign-in loops back to the login page | You are on `http://` or a name Caddy has no certificate for. Use the `https://SITE_ADDRESS` exactly. |
| `web` build killed or `npm` out of memory | The server is too small. Use `t2.medium` (4 GB) or larger. |
| `UnauthorizedOperation` on `run-instances` | The instance type or Region is not allowed for your account. The cohort account allows only `t2.micro`, `t2.medium`, `t2.xlarge` and a few `m4` sizes in `us-east-1`. Add `--dry-run` to test a type without launching. |
| `UnauthorizedOperation` or `AccessDenied` on EC2 or `ssm get-parameter` in another Region | Your account allows EC2 and the AMI parameter only in `us-east-1`. Set `$REGION = "us-east-1"`. |
| `AccessDeniedException` on `InvokeModel` when you run the check from your laptop, even though the model is enabled | Your own user has no Bedrock permission (the cohort account has none). Give your administrator [ADMIN-REQUEST.md](ADMIN-REQUEST.md). The server's role is separate and gets its Bedrock permission in step 2. |
| `AccessDeniedException` on `ListFoundationModels` or `ListInferenceProfiles` | Same cause. To read the model ids you need the catalogue permission in [iam/deployer-bedrock-policy.json](iam/deployer-bedrock-policy.json), or read the id from the Bedrock console. |
| Grafana's drill-down panels show an error | The Infinity plugin did not download: the first start needs internet. Check `dc logs grafana`, then `dc --profile observability restart grafana`. |
| Prometheus shows the `api` target down or `401` | The observer key is missing or the API has not loaded it. Run `python3 observability/setup.py --aws` again, then `dc restart api`. |
| `aws ssm start-session` port forward fails | The Session Manager plugin is not installed (install it and open a new terminal; the error says "SessionManagerPlugin is not found"), or your user lacks `ssm:StartSession` on the `AWS-StartPortForwardingSession` document (included in `iam/deployer-policy.json`). |
| Dashboards are empty | Nothing has been triaged yet, or the exporter cannot read the agent's audit log. Run `BRAIN=mock bash deploy/aws/triage-all.sh` and check `dc logs agent-exporter`. |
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

If you delivered the code through S3, also empty and delete that bucket (`aws s3 rm s3://BUCKET --recursive`, then `aws s3api delete-bucket --bucket BUCKET --region $REGION`), and check afterwards that nothing is left: `aws ec2 describe-instances`, `describe-addresses` and `describe-security-groups` should show none of the ClaimSense resources, and `aws iam get-role --role-name claimsense-server` should say it does not exist.

Terminating the instance deletes its disk and everything in `/data`.
