import mysql.connector
from mysql.connector import pooling
from config import Config

_pool = None


def get_pool():
    """Create (once) and return a MySQL connection pool."""
    global _pool
    if _pool is None:
        _pool = mysql.connector.pooling.MySQLConnectionPool(
            pool_name="library_pool",
            pool_size=5,
            host=Config.DB_HOST,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            database=Config.DB_NAME,
            port=Config.DB_PORT,
        )
    return _pool


def get_db():
    """Get a single connection from the pool. Caller must close() it."""
    return get_pool().get_connection()


def run_query(query, params=None, fetchone=False, fetchall=False, commit=False):
    """
    Small helper so routes don't repeat connect/cursor/close boilerplate.
    Returns:
        - list of dict rows if fetchall=True
        - single dict row if fetchone=True
        - lastrowid if commit=True and it's an INSERT
        - True on plain commit success
    """
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(query, params or ())
        result = None
        if fetchall:
            result = cursor.fetchall()
        elif fetchone:
            result = cursor.fetchone()
        if commit:
            conn.commit()
            if result is None:
                result = cursor.lastrowid or True
        return result
    finally:
        cursor.close()
        conn.close()
