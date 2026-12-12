@echo off
setlocal
title AGFO Remote kurulumu
set "SRC=%~dp0"
set "DEST=%LOCALAPPDATA%\AGFO Remote"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo .NET Framework 4 derleyicisi bulunamadi.
  pause
  exit /b 1
)
if not exist "%SRC%agfo-remote.json" (
  echo agfo-remote.json yok. Paketi AGFO Remote panelinden yeniden indirin.
  pause
  exit /b 1
)
echo AGFO Remote derleniyor...
taskkill /im AGFORemote.exe /f >nul 2>&1
if not exist "%DEST%" mkdir "%DEST%"
for %%I in ("%CSC%") do set "WPF=%%~dpIWPF"
set "ICON="
if exist "%SRC%agfo.ico" set "ICON=/win32icon:"%SRC%agfo.ico""
"%CSC%" /nologo /target:winexe /optimize+ /out:"%DEST%\AGFORemote.exe" /lib:"%WPF%" %ICON% /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll /r:System.Xaml.dll /r:WindowsBase.dll /r:PresentationCore.dll /r:PresentationFramework.dll /r:WindowsFormsIntegration.dll "%SRC%src\*.cs"
if errorlevel 1 (
  echo.
  echo Derleme basarisiz. Bu pencerenin ekran goruntusunu gonderin.
  pause
  exit /b 1
)
copy /y "%SRC%agfo-remote.json" "%DEST%\agfo-remote.json" >nul
copy /y "%SRC%kaldir.bat" "%DEST%\kaldir.bat" >nul
if exist "%DEST%\guncelleme" rmdir /s /q "%DEST%\guncelleme"
if exist "%DEST%\klasik.txt" del /q "%DEST%\klasik.txt"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$w=New-Object -ComObject WScript.Shell; foreach($d in @([Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('Desktop'))){ $s=$w.CreateShortcut((Join-Path $d 'AGFO Remote.lnk')); $s.TargetPath=(Join-Path $env:LOCALAPPDATA 'AGFO Remote\AGFORemote.exe'); $s.Save() }"
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v AGFORemote /t REG_SZ /d "\"%DEST%\AGFORemote.exe\" /gizli" /f >nul
start "" "%DEST%\AGFORemote.exe"
echo.
echo AGFO Remote kuruldu ve acildi. Masaustunde kisayolu var.
timeout /t 4 >nul
