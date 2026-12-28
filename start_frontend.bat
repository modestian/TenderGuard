@echo off
setlocal
cd /d "%~dp0frontend"
if not exist node_modules (
  npm install
  if errorlevel 1 exit /b 1
)
npm run dev
