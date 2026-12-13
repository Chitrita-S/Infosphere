#!/bin/bash
# Setup script for Linux / macOS
set -e

echo "== ToolCrib Setup =="

# 1. Create virtual environment
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

# 2. Activate it
source venv/bin/activate

# 3. Install dependencies
echo "Installing dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

# 4. Create .env if missing
if [ ! -f ".env" ]; then
    cp .env.example .env
    echo "Created .env from .env.example — EDIT IT with your MySQL password before running!"
fi

echo ""
echo "Setup complete!"
echo "Next steps:"
echo "  1. Edit .env with your MySQL credentials"
echo "  2. Load the database:  mysql -u root -p < schema.sql"
echo "  3. Create your admin login:  python create_admin.py"
echo "  4. Run the app:  python app.py"
echo "  5. Open http://127.0.0.1:5000 in your browser"
