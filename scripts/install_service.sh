#!/bin/bash
# systemdサービスとしてインストール

set -e

echo "systemdサービスをインストール..."

sudo cp systemd/energy-system.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable energy-system
sudo systemctl start energy-system

echo "サービスインストール完了"
echo "ステータス確認: sudo systemctl status energy-system"
echo "ログ確認: sudo journalctl -u energy-system -f"
