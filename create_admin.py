"""
Run this once after setting up the database to create (or reset) the
admin login. This guarantees the password hash matches your installed
Werkzeug version (the one shipped in schema.sql is just a placeholder).

Usage:
    python create_admin.py
"""
from werkzeug.security import generate_password_hash
from db import run_query

def main():
    print("=== Create / Reset Admin Account ===")
    full_name = input("Admin full name [Library Admin]: ").strip() or "Library Admin"
    email = input("Admin email [admin@college.edu]: ").strip() or "admin@college.edu"
    username = input("Admin username [admin]: ").strip() or "admin"
    password = input("Admin password [admin123]: ").strip() or "admin123"

    password_hash = generate_password_hash(password)
    existing = run_query("SELECT id FROM users WHERE username=%s", (username,), fetchone=True)

    if existing:
        run_query(
            "UPDATE users SET full_name=%s, email=%s, password_hash=%s, role='admin' WHERE username=%s",
            (full_name, email, password_hash, username), commit=True
        )
        print(f"Existing user '{username}' updated to admin with the new password.")
    else:
        run_query(
            """INSERT INTO users (full_name, email, username, password_hash, role)
               VALUES (%s,%s,%s,%s,'admin')""",
            (full_name, email, username, password_hash), commit=True
        )
        print(f"Admin account '{username}' created.")

    print(f"\nLogin with -> username: {username}  |  password: {password}")

if __name__ == "__main__":
    main()
