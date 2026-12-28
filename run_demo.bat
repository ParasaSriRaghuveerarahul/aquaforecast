@echo off
rem One-command demo. Edit the topic name below, then double-click.
set NTFY_TOPIC=aquaforecast-CHANGE-ME-4821
rem Local demo: sign-in is OFF. For real use set AQUA_AUTH=enforced and AQUA_ADMIN_PASSWORD.
set AQUA_AUTH=open
set ALERT_PROVIDER=ntfy
set ALERT_PHONES=9876543210
cd /d "%~dp0backend"
pip install -q -r requirements.txt
echo Open http://localhost:8000  ^>  Red Alert Demo  ^>  Send alert
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
