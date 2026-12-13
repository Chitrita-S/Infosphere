import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
    DEBUG = os.getenv("FLASK_DEBUG", "True") == "True"

    # MySQL
    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "toolcrib_system")
    DB_PORT = int(os.getenv("DB_PORT", 3306))

    # Mail
    MAIL_SERVER = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = int(os.getenv("MAIL_PORT", 587))
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_SENDER_NAME = os.getenv("MAIL_SENDER_NAME", "Tool Crib")

    # Tool crib rules
    DEFAULT_LOAN_HOURS = int(os.getenv("DEFAULT_LOAN_HOURS", 8))
    MAINTENANCE_REMINDER_DAYS = int(os.getenv("MAINTENANCE_REMINDER_DAYS", 3))
    REMINDER_HOUR = int(os.getenv("REMINDER_HOUR", 9))   # daily auto-reminder time (24h)
