@echo off
title AGFO Remote kaldirma
taskkill /im AGFORemote.exe /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v AGFORemote /f >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach($d in @([Environment]::GetFolderPath(Programs),[Environment]::GetFolderPath(Desktop))){ Remove-Item -LiteralPath (Join-Path $d AGFO Remote.lnk) -ErrorAction SilentlyContinue }"
echo AGFO Remote kaldiriliyor...
start "" /b cmd /c "timeout /t 2 >nul & rmdir /s /q ""%LOCALAPPDATA%\AGFO Remote"""
echo Kaldirildi.
