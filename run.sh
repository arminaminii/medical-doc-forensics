#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
echo "=== MedForensics v7 — راه‌اندازی خودکار سامانه جرم‌شناسی اسناد درمانی ==="

if [ ! -d ".venv" ]; then
  echo "[1/3] ساخت محیط مجازی پایتون..."
  python3 -m venv .venv
fi

source .venv/bin/activate
echo "[2/3] بررسی و نصب وابستگی‌ها..."
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

echo "[3/3] اعمال مایگریشن‌های Django 5 و اجرای سرور روی پورت 8000..."
python3 manage.py migrate --noinput
echo ""
echo "  داشبورد مدرن فارسی:   http://127.0.0.1:8000/"
echo "  پنل مدیریت فارسی:     http://127.0.0.1:8000/admin/"
echo ""
python3 manage.py runserver 0.0.0.0:8000
