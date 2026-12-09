@echo off
chcp 65001 >nul
title Reels Auto Poster
cd /d "%~dp0"

where rclone >nul 2>nul || echo [CANH BAO] Chua cai rclone - app van mo duoc nhung khong doc duoc Drive. Xem HUONG_DAN_CAI_DAT.md

if not exist ".venv\Scripts\python.exe" (
  echo Lan dau chay: dang tao moi truong Python...
  python -m venv .venv || goto :err
)
rem Cai/cap nhat thu vien theo requirements.txt (nhanh, khong can mang neu da du)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || echo [CANH BAO] Chua cai/cap nhat duoc thu vien - van thu mo app.

echo Dang mo Reels Auto Poster tai http://127.0.0.1:8765 ...
echo Giu cua so nay mo trong luc dung app. Dong cua so = dung app va dung lich.
rem boot.py chay app, tu mo lai sau khi Cap nhat, tu quay lui neu ban moi loi.
rem "& exit /b" o CUNG dong: nut Cap nhat co the thay file .bat nay trong luc dang chay.
".venv\Scripts\python.exe" boot.py & exit /b

:err
echo.
echo [LOI] Khong tao duoc moi truong Python. Kiem tra da cai Python 3.11+ (xem HUONG_DAN_CAI_DAT.md).
pause
