#!/bin/bash
# EC2 user data for Ubuntu Server 24.04: installs Docker Engine and the Compose plugin from Docker's own
# apt repository, plus git. It runs once, as root, at first boot. It contains no secrets.
# Progress is logged to /var/log/cloud-init-output.log. When it finishes, /var/lib/claimsense-bootstrap-done exists.
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y ca-certificates curl git

install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  > /etc/apt/sources.list.d/docker.list

apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
usermod -aG docker ubuntu

touch /var/lib/claimsense-bootstrap-done
