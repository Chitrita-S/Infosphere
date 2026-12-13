@echo off
echo == ToolCrib Setup ==

IF NOT EXIST venv (
    echo Creating virtual environment...
    python -m venv venv
)

call venv\Scripts\activate.bat

echo Installing dependencies...
pip install --upgrade pip
pip install -r requirements.txt

IF NOT EXIST .env (
    copy .env.example .env
    echo Created .env from .env.example — EDIT IT with your MySQL password before running!
)

echo.
echo Setup complete!
echo Next steps:
echo   1. Edit .env with your MySQL credentials
echo   2. Load the database:  mysql -u root -p ^< schema.sql
echo   3. Create your admin login:  python create_admin.py
echo   4. Run the app:  python app.py
echo   5. Open http://127.0.0.1:5000 in your browser
pause
