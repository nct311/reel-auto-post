@echo off
rem Dong goi bo cai "Setup ReelsAutoPoster.exe" (cua so desktop Electron + code Python) tu thu muc desktop\.
rem Can Node.js. Bo cai KHONG chua token, App Secret, danh sach Page hay SQLite cua may build.
cd /d "%~dp0..\desktop"
if not exist node_modules call npm install || exit /b 1
call node stage_program.js || exit /b 1
call npx electron-builder --win nsis --x64 || exit /b 1
copy /y "dist\Setup ReelsAutoPoster.exe" "..\Setup ReelsAutoPoster.exe" >nul || exit /b 1
echo Da tao "Setup ReelsAutoPoster.exe"
