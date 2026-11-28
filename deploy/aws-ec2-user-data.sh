#!/bin/bash
# Paste into "User data" when launching an Ubuntu 22.04/24.04 EC2 instance (t3.small or bigger),
# with a security group allowing inbound TCP 80. Replace REPO_URL with your Git repository.
# (Or scp the project folder to the instance and run the docker commands manually.)
set -e
REPO_URL="https://github.com/YOUR_USERNAME/smart-pollution-dashboard.git"

apt-get update -y
apt-get install -y docker.io git
systemctl enable --now docker

git clone "$REPO_URL" /opt/pollution
cd /opt/pollution
docker build -t pollution-dashboard .
docker volume create pollution_data
docker run -d --name pollution --restart unless-stopped \
  -p 80:8000 -v pollution_data:/data pollution-dashboard
