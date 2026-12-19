@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === MedForensics v7 — راه اندازی خودکار سامانه جرم شناسی اسناد درمانی ===

if not exist ".venv" (
  echo [1/3] ساخت محيط مجازي پايتون...
  python -m venv .venv
)

call .venv\Scripts\activate.bat
echo [2/3] بررسي و نصب وابستگي ها...
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

echo [3/3] اعمال مايگريشن هاي Django 5 و اجراي سرور روي پورت 8000...
python manage.py migrate --noinput
echo.
echo   داشبورد مدرن فارسي:   http://127.0.0.1:8000/
echo   پنل مديريت فارسي:     http://127.0.0.1:8000/admin/
echo.
python manage.py runserver 0.0.0.0:8000
