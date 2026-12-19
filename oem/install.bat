@echo off
rem ==== Pad bridge: runs once at the end of the automatic Windows install ====
rem Installs Python, the ViGEmBus driver, vgamepad and the controller receiver.
setlocal EnableExtensions
set "SRC=%~dp0"
set "DEST=C:\PadBridge"
set "LOG=%DEST%\install.log"
set "PYVER=3.12.10"
set "PYEXE=C:\Program Files\Python312\python.exe"
set "PYW=C:\Program Files\Python312\pythonw.exe"
set "VIGEM_URL=https://github.com/nefarius/ViGEmBus/releases/download/v1.22.0/ViGEmBus_1.22.0_x64_x86_arm64.exe"
set "PY_URL=https://www.python.org/ftp/python/%PYVER%/python-%PYVER%-amd64.exe"
set "TMPD=%TEMP%\padbridge"

if not exist "%DEST%" mkdir "%DEST%"
if not exist "%TMPD%" mkdir "%TMPD%"
echo [%date% %time%] pad bridge install start>>"%LOG%"

rem ---- wait for network (up to ~2 min) ----
for /l %%i in (1,1,24) do (
  curl.exe -s -o nul -I https://www.python.org && goto :net_ok
  timeout /t 5 /nobreak >nul
)
echo no network, continuing anyway>>"%LOG%"
:net_ok

rem ---- Python ----
if exist "%PYEXE%" goto :py_ok
echo downloading Python %PYVER%>>"%LOG%"
curl.exe -L --retry 5 -o "%TMPD%\python.exe" "%PY_URL%" >>"%LOG%" 2>&1
"%TMPD%\python.exe" /quiet InstallAllUsers=1 PrependPath=1 Include_test=0 Include_launcher=1 >>"%LOG%" 2>&1
echo python installer exit %errorlevel% >>"%LOG%"
:py_ok

rem ---- ViGEmBus driver (1.22.0) ----
call :vigem_check && goto :vigem_ok
echo downloading ViGEmBus>>"%LOG%"
curl.exe -L --retry 5 -o "%TMPD%\vigembus.exe" "%VIGEM_URL%" >>"%LOG%" 2>&1
rem Publisher-declared silent switches (winget manifest):
"%TMPD%\vigembus.exe" /exenoui /qn /norestart >>"%LOG%" 2>&1
echo vigembus /exenoui /qn exit %errorlevel% >>"%LOG%"
call :vigem_check && goto :vigem_ok
rem Burn-style switches, in case the bundle wants those:
"%TMPD%\vigembus.exe" /quiet /norestart >>"%LOG%" 2>&1
echo vigembus /quiet exit %errorlevel% >>"%LOG%"
call :vigem_check && goto :vigem_ok
echo ViGEmBus 1.22 did not install silently; will try vgamepad's bundled MSI after pip>>"%LOG%"
set "VIGEM_FALLBACK=1"
:vigem_ok

rem ---- vgamepad (skip its interactive driver prompt; driver handled above) ----
set "VGAMEPAD_SKIP_VIGEMBUS_INSTALL=true"
"%PYEXE%" -m pip install --disable-pip-version-check --no-input --upgrade pip >>"%LOG%" 2>&1
"%PYEXE%" -m pip install --disable-pip-version-check --no-input vgamepad >>"%LOG%" 2>&1
echo pip vgamepad exit %errorlevel% >>"%LOG%"

if not defined VIGEM_FALLBACK goto :vigem_done
set "VIGEM_MSI=C:\Program Files\Python312\Lib\site-packages\vgamepad\win\vigem\install\x64\ViGEmBusSetup_x64.msi"
if not exist "%VIGEM_MSI%" goto :msi_missing
msiexec /i "%VIGEM_MSI%" /qn /norestart /l*v "%DEST%\vigem-msi.log"
echo vigembus 1.17 msi exit %errorlevel% >>"%LOG%"
:msi_missing
call :vigem_check || echo WARNING: ViGEmBus still not installed>>"%LOG%"
:vigem_done

rem ---- receiver ----
copy /y "%SRC%receiver.py" "%DEST%\receiver.py" >>"%LOG%" 2>&1

rem ---- firewall ----
netsh advfirewall firewall delete rule name="PadBridge 8765" >nul 2>&1
netsh advfirewall firewall add rule name="PadBridge 8765" dir=in action=allow protocol=TCP localport=8765 profile=any >>"%LOG%" 2>&1

rem ---- auto start: at boot as SYSTEM (no window), restart on failure ----
rem --- LTSC has no Xbox Game Bar: silence the 'ms-gamebar' popup the virtual Xbox pad triggers ---
reg add "HKCR\ms-gamebar" /ve /d "URL:ms-gamebar" /f >>"%LOG%" 2>&1
reg add "HKCR\ms-gamebar" /v "URL Protocol" /d "" /f >>"%LOG%" 2>&1
reg add "HKCR\ms-gamebar" /v NoOpenWith /d "" /f >>"%LOG%" 2>&1
reg add "HKCR\ms-gamebar\shell\open\command" /ve /d "\"%SystemRoot%\System32\systray.exe\"" /f >>"%LOG%" 2>&1
reg add "HKCR\ms-gamebarservices" /ve /d "URL:ms-gamebarservices" /f >>"%LOG%" 2>&1
reg add "HKCR\ms-gamebarservices" /v "URL Protocol" /d "" /f >>"%LOG%" 2>&1
reg add "HKCR\ms-gamebarservices" /v NoOpenWith /d "" /f >>"%LOG%" 2>&1
reg add "HKCR\ms-gamebarservices\shell\open\command" /ve /d "\"%SystemRoot%\System32\systray.exe\"" /f >>"%LOG%" 2>&1
reg add "HKLM\SOFTWARE\Policies\Microsoft\Windows\GameDVR" /v AllowGameDVR /t REG_DWORD /d 0 /f >>"%LOG%" 2>&1

schtasks /delete /tn "PadBridge Receiver" /f >nul 2>&1
schtasks /create /tn "PadBridge Receiver" /tr "\"%PYW%\" \"%DEST%\receiver.py\"" /sc onstart /ru SYSTEM /rl highest /f >>"%LOG%" 2>&1
rem Also at every logon, in case the boot-time start raced the driver (receiver exits if one is already running).
schtasks /create /tn "PadBridge Receiver (logon)" /tr "\"%PYW%\" \"%DEST%\receiver.py\"" /sc onlogon /ru SYSTEM /rl highest /f >>"%LOG%" 2>&1
schtasks /run /tn "PadBridge Receiver" >>"%LOG%" 2>&1

echo [%date% %time%] pad bridge install done>>"%LOG%"
endlocal
exit /b 0

:vigem_check
sc query ViGEmBus >nul 2>&1
exit /b %errorlevel%
