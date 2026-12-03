@echo off
cd /d "C:\Users\ocin\Documents\Gemini trading"

echo Henter nyeste testresultater fra GitHub...
git fetch origin main
git reset --hard origin/main

:: Fjern eventuelt "::" foran næste linje, hvis du bruger et virtuelt miljø:
:: call .venv\Scripts\activate.bat

start "" "http://localhost:8501"
python -m streamlit run dashboard.py