#!/usr/bin/env bash
# One-shot setup for an Oracle Cloud Free Tier VM (Ubuntu 22.04/24.04, ARM A1 or AMD Micro).
# Installs Python + Chromium, clones the project, then runs the automatic site recon.
#
#   curl -fsSL https://raw.githubusercontent.com/singwillychen/Finding-good-bargain-cruise/claude/peaceful-fermat-hcartv/scripts/oracle_setup.sh | bash
#
# Safe to run again: it updates the checkout and re-runs the recon.
set -euo pipefail

REPO=https://github.com/singwillychen/Finding-good-bargain-cruise.git
BRANCH=${BRANCH:-claude/peaceful-fermat-hcartv}
DIR=${DIR:-$HOME/cruise}

echo "== 1/4 系統套件"
sudo apt-get update -qq
sudo apt-get install -y -qq git python3-venv python3-pip zip >/dev/null

# The AMD Micro shape has 1 GB RAM: Chromium needs swap to survive there.
if [ "$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)" -lt 3000 ] && ! swapon --show | grep -q .; then
  echo "== 記憶體小於 3GB，加 2GB swap"
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "== 2/4 下載專案"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch -q origin "$BRANCH" && git -C "$DIR" checkout -q "$BRANCH" && git -C "$DIR" pull -q
else
  git clone -q -b "$BRANCH" "$REPO" "$DIR"
fi
cd "$DIR"

echo "== 3/4 Python 環境與 Chromium（第一次約 3-5 分鐘）"
python3 -m venv .venv
.venv/bin/pip install -q -U pip
.venv/bin/pip install -q -e .
sudo .venv/bin/python -m playwright install-deps chromium >/dev/null
.venv/bin/python -m playwright install chromium >/dev/null

echo "== 4/4 自動偵察兩個網站（約 5-10 分鐘）"
rm -rf recon_output recon_output.zip
.venv/bin/python scripts/recon.py --auto

cat <<EOF

全部完成。在你自己的電腦上執行這一行，把結果抓回來：

    scp -i <你的私鑰檔> ubuntu@<VM 的公用 IP>:$DIR/recon_output.zip .

再把 recon_output.zip 傳到對話裡給 Claude。
EOF
