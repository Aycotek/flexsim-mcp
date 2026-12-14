@echo off
rem Ajoute le serveur MCP flexsim a Claude Code, pour tous les projets.
call claude mcp add flexsim -s user -- python -I "%~dp0server.py"
pause
