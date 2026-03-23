#!/bin/bash
# =============================================================================
# Raspberry Pi セットアップスクリプト
# =============================================================================

set -e

echo "========================================="
echo "  Home Energy System - RPi Setup"
echo "========================================="

# システム更新
echo "[1/6] システム更新..."
sudo apt-get update && sudo apt-get upgrade -y

# Python & 必要パッケージ
echo "[2/6] Python環境セットアップ..."
sudo apt-get install -y python3 python3-pip python3-venv python3-dev
sudo apt-get install -y i2c-tools libgpiod-dev

# I2C / SPI 有効化
echo "[3/6] I2C/SPI有効化..."
sudo raspi-config nonint do_i2c 0
sudo raspi-config nonint do_spi 0

# 仮想環境作成
echo "[4/6] Python仮想環境作成..."
INSTALL_DIR="$HOME/energy-system"
mkdir -p "$INSTALL_DIR"
cd "$INSTALL_DIR"

python3 -m venv venv
source venv/bin/activate

# 依存パッケージインストール
echo "[5/6] パッケージインストール..."
pip install --upgrade pip
pip install -r requirements.txt

# RPi専用パッケージ
pip install RPi.GPIO
pip install adafruit-circuitpython-ina219
pip install adafruit-circuitpython-bme280
pip install adafruit-circuitpython-mcp3xxx
pip install smbus2

# データディレクトリ
echo "[6/6] ディレクトリ作成..."
mkdir -p data

echo ""
echo "========================================="
echo "  セットアップ完了"
echo "  起動: python src/main.py"
echo "  Dashboard: http://$(hostname -I | awk '{print $1}'):8080"
echo "========================================="
