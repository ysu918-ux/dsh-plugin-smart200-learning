@echo off
setlocal
set "PY="
if defined SMART200_PY (
  set "PY=%SMART200_PY%"
) else (
  where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo smart200ctl: 找不到 python；请设置 SMART200_PY 指向装有 smart200_mcp 的解释器。 1>&2
  endlocal & exit /b 3
)
"%PY%" "%~dp0smart200ctl.py" %*
endlocal & exit /b %ERRORLEVEL%
