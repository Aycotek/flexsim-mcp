@echo off
rem Ajoute le serveur MCP flexsim a Claude Code, pour tous les projets.
set "CLAUDE=claude"
where claude >nul 2>nul || set "CLAUDE=%USERPROFILE%\.local\bin\claude.exe"
call "%CLAUDE%" mcp add flexsim -s user -- python -I "%~dp0server.py"
if errorlevel 1 echo Echec : verifiez que Claude Code est installe.
pause
