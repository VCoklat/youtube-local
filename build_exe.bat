@echo off
REM Build ONE file: dist\youtube-local.exe (FileBrowser Quantum bundled inside).
REM
REM Butuh: Python 3.9+ (python.org). Untuk FileBrowser, salah satu:
REM   a) taruh filebrowser.exe di folder fb-bin\  (paling mudah), atau
REM   b) taruh source FileBrowser di folder filebrowser-src\ dan pasang
REM      Go (go.dev) + Node.js (nodejs.org); skrip ini akan mem-build-nya.
setlocal
cd /d "%~dp0"

if exist fb-bin\filebrowser.exe goto :python
if not exist filebrowser-src\backend\go.mod goto :nofb
where go >nul 2>nul || goto :nofb
where npm >nul 2>nul || goto :nofb

echo === Build FileBrowser frontend ===
pushd filebrowser-src\frontend
call npm ci || goto :error
call npm run build || goto :error
popd
if exist filebrowser-src\frontend\dist (
    if not exist filebrowser-src\backend\internal\web\dist mkdir filebrowser-src\backend\internal\web\dist
    xcopy /E /Y /Q filebrowser-src\frontend\dist\* filebrowser-src\backend\internal\web\dist\ >nul
)
echo === Build filebrowser.exe ===
pushd filebrowser-src\backend
set CGO_ENABLED=0
go build -trimpath -tags analytics -ldflags "-s -w" -o ..\..\fb-bin\filebrowser.exe . || goto :error
popd
goto :python

:nofb
echo PERINGATAN: FileBrowser tidak ikut di-build (lihat keterangan di atas file ini).
echo.

:python
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% -m venv .build-venv || goto :error
call .build-venv\Scripts\activate.bat || goto :error
python -m pip install --upgrade pip || goto :error
python -m pip install -r requirements.txt pyinstaller || goto :error

set "FBARG="
if exist fb-bin\filebrowser.exe set "FBARG=--add-binary fb-bin\filebrowser.exe;filebrowser-bin"

pyinstaller --noconfirm --clean --onefile --console ^
    --name youtube-local ^
    --icon youtube\static\favicon.ico ^
    --add-data "youtube\templates;youtube\templates" ^
    --add-data "youtube\static;youtube\static" ^
    --add-data "youtube\opensearch.xml;youtube" ^
    %FBARG% ^
    --collect-submodules youtube ^
    --collect-submodules gevent ^
    --hidden-import readability ^
    --hidden-import lxml.html ^
    launcher.py || goto :error

echo.
echo Selesai: dist\youtube-local.exe
pause
exit /b 0

:error
echo.
echo Build gagal.
pause
exit /b 1
