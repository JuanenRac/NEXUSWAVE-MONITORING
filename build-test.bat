@echo off
REM NEXUSWAVE-MONITORING. Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
py -3 "%~dp0tools\nexuswave_project_tool.py" build-test "%~dp0."
exit /b %ERRORLEVEL%
