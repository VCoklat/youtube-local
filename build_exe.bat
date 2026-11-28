@echo off
REM Build youtube-local.exe with PyInstaller.
REM Butuh Python 3.9+ dari python.org (centang "Add python.exe to PATH").
setlocal
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

%PY% -m venv .build-venv || goto :error
call .build-venv\Scripts\activate.bat || goto :error
python -m pip install --upgrade pip || goto :error
python -m pip install -r requirements.txt pyinstaller || goto :error

pyinstaller --noconfirm --clean --onefile --console ^
    --name youtube-local ^
    --icon youtube\static\favicon.ico ^
    --add-data "youtube\templates;youtube\templates" ^
    --add-data "youtube\static;youtube\static" ^
    --add-data "youtube\opensearch.xml;youtube" ^
    --collect-submodules youtube ^
    --collect-submodules gevent ^
    --hidden-import readability ^
    --hidden-import lxml.html ^
    launcher.py || goto :error

echo.
echo Mengunduh FileBrowser Quantum (rilis terbaru)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12';" ^
  "Invoke-WebRequest 'https://github.com/gtsteffaniak/filebrowser/releases/latest/download/filebrowser.zip' -OutFile 'dist\filebrowser.zip';" ^
  "Expand-Archive -Force 'dist\filebrowser.zip' 'dist\fb-tmp';" ^
  "Get-ChildItem 'dist\fb-tmp' -Recurse -Filter filebrowser.exe | Select-Object -First 1 | Copy-Item -Destination 'dist\filebrowser.exe';" ^
  "Remove-Item -Recurse -Force 'dist\fb-tmp','dist\filebrowser.zip'"
if not exist dist\filebrowser.exe echo PERINGATAN: filebrowser.exe gagal diunduh. Unduh manual dari github.com/gtsteffaniak/filebrowser/releases dan taruh di folder dist.

echo.
echo Selesai: dist\youtube-local.exe + dist\filebrowser.exe
echo Taruh file kosong "settings.txt" di samping .exe untuk mode portable.
pause
exit /b 0

:error
echo.
echo Build gagal.
pause
exit /b 1
