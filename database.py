import hashlib
import os
import re
import secrets
import sqlite3
from datetime import datetime

try:
    import psycopg2
    import psycopg2.extras
    HAS_POSTGRES = True
except ImportError:
    HAS_POSTGRES = False

DB_PATH = "fraudshield.db"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
USE_POSTGRES = bool(
    DATABASE_URL and DATABASE_URL.startswith(("postgres://", "postgresql://")) and HAS_POSTGRES
)


def hash_indicator(value: str) -> str:
    """Create an irreversible SHA-256 hash for privacy-safe cross-store fraud ring checks."""
    cleaned = "".join(ch for ch in (value or "").lower().strip() if ch.isalnum())
    if not cleaned:
        return ""
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def hash_password(password: str, salt: str = None) -> str:
    """Hash merchant password using PBKDF2-HMAC-SHA256."""
    use_salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), use_salt.encode("utf-8"), 100_000)
    return f"{use_salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or "$" not in stored_hash:
        return False
    salt, _ = stored_hash.split("$", 1)
    return hash_password(password, salt) == stored_hash


def _adapt_sql_for_postgres(sql: str) -> str:
    adapted = re.sub(
        r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT",
        "SERIAL PRIMARY KEY",
        sql,
        flags=re.IGNORECASE,
    )
    adapted = adapted.replace("?", "%s")
    return adapted


class PgCursorWrapper:
    def __init__(self, raw_cursor):
        self._cur = raw_cursor
        self.lastrowid = None
        self._is_pragma = False

    def execute(self, sql: str, params=()):
        stripped = sql.lstrip().upper()
        if stripped.startswith("PRAGMA "):
            self._is_pragma = True
            self.lastrowid = None
            return self

        self._is_pragma = False
        pg_sql = _adapt_sql_for_postgres(sql)
        pg_sql = re.sub(
            r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(?!IF\s+NOT\s+EXISTS)",
            r"ALTER TABLE \1 ADD COLUMN IF NOT EXISTS ",
            pg_sql,
            flags=re.IGNORECASE,
        )
        if pg_sql.lstrip().upper().startswith("INSERT ") and "RETURNING" not in pg_sql.upper():
            try:
                self._cur.execute(pg_sql + " RETURNING id", params)
                row = self._cur.fetchone()
                self.lastrowid = row["id"] if row and "id" in row else None
                return self
            except Exception:
                self._cur.connection.rollback()
        self._cur.execute(pg_sql, params)
        self.lastrowid = None
        return self

    def fetchone(self):
        if self._is_pragma:
            return None
        return self._cur.fetchone()

    def fetchall(self):
        if self._is_pragma:
            return []
        return self._cur.fetchall()


class PgConnectionWrapper:
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self):
        return PgCursorWrapper(self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor))

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


def get_connection():
    if USE_POSTGRES:
        conn = psycopg2.connect(DATABASE_URL)
        return PgConnectionWrapper(conn)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS merchants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            store_name TEXT NOT NULL,
            email TEXT UNIQUE,
            password_hash TEXT,
            api_key TEXT UNIQUE NOT NULL,
            webhook_secret TEXT NOT NULL,
            decline_threshold INTEGER DEFAULT 65,
            review_threshold INTEGER DEFAULT 35,
            created_at TEXT NOT NULL
        )
    """)

    # Ensure auth and Shopify integration columns exist on both PostgreSQL and SQLite
    if USE_POSTGRES:
        cur.execute("ALTER TABLE merchants ADD COLUMN IF NOT EXISTS email TEXT")
        cur.execute("ALTER TABLE merchants ADD COLUMN IF NOT EXISTS password_hash TEXT")
        cur.execute("ALTER TABLE merchants ADD COLUMN IF NOT EXISTS shop_domain TEXT")
        cur.execute("ALTER TABLE merchants ADD COLUMN IF NOT EXISTS shopify_access_token TEXT")
        cur.execute("ALTER TABLE merchants ADD COLUMN IF NOT EXISTS shopify_webhook_secret TEXT")
    else:
        cur.execute("PRAGMA table_info(merchants)")
        cols = {row["name"] for row in cur.fetchall()}
        if "email" not in cols:
            cur.execute("ALTER TABLE merchants ADD COLUMN email TEXT")
        if "password_hash" not in cols:
            cur.execute("ALTER TABLE merchants ADD COLUMN password_hash TEXT")
        if "shop_domain" not in cols:
            cur.execute("ALTER TABLE merchants ADD COLUMN shop_domain TEXT")
        if "shopify_access_token" not in cols:
            cur.execute("ALTER TABLE merchants ADD COLUMN shopify_access_token TEXT")
        if "shopify_webhook_secret" not in cols:
            cur.execute("ALTER TABLE merchants ADD COLUMN shopify_webhook_secret TEXT")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            merchant_id INTEGER NOT NULL,
            transaction_id TEXT NOT NULL,
            full_name TEXT,
            email TEXT,
            phone_number TEXT,
            phone_hash TEXT,
            address_hash TEXT,
            card_bin TEXT,
            card_last4 TEXT,
            ip_country TEXT,
            billing_address TEXT,
            shipping_address TEXT,
            amount REAL DEFAULT 0.0,
            payment_method TEXT DEFAULT 'Prepaid',
            discount_code TEXT,
            quantity INTEGER DEFAULT 1,
            risk_score INTEGER DEFAULT 0,
            decision TEXT DEFAULT 'APPROVE',
            warehouse_action TEXT DEFAULT 'SHIP IMMEDIATELY',
            fraud_type TEXT DEFAULT 'Clean',
            reasons TEXT,
            analyst_note TEXT,
            shopify_order_id TEXT,
            shopify_sync_status TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (merchant_id) REFERENCES merchants(id)
        )
    """)

    # Safely add Shopify order ID & sync status columns to existing Neon PostgreSQL / SQLite tables
    if USE_POSTGRES:
        cur.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS analyst_note TEXT")
        cur.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS shopify_order_id TEXT")
        cur.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS shopify_sync_status TEXT")
    else:
        cur.execute("PRAGMA table_info(transactions)")
        tx_cols = {row["name"] for row in cur.fetchall()}
        if "analyst_note" not in tx_cols:
            cur.execute("ALTER TABLE transactions ADD COLUMN analyst_note TEXT")
        if "shopify_order_id" not in tx_cols:
            cur.execute("ALTER TABLE transactions ADD COLUMN shopify_order_id TEXT")
        if "shopify_sync_status" not in tx_cols:
            cur.execute("ALTER TABLE transactions ADD COLUMN shopify_sync_status TEXT")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS audit_leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            store_url TEXT NOT NULL,
            platform TEXT,
            contact TEXT NOT NULL,
            monthly_volume TEXT,
            status TEXT DEFAULT 'NEW',
            created_at TEXT NOT NULL
        )
    """)
    if USE_POSTGRES:
        cur.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS cleared_at TEXT")
    else:
        cur.execute("PRAGMA table_info(transactions)")
        tx_cols = {row["name"] for row in cur.fetchall()}
        if "cleared_at" not in tx_cols:
            cur.execute("ALTER TABLE transactions ADD COLUMN cleared_at TEXT")

    cur.execute("SELECT id FROM merchants WHERE api_key = ?", ("fs_live_demo_key_2026",))
    if not cur.fetchone():
        cur.execute(
            """
            INSERT INTO merchants (store_name, email, password_hash, api_key, webhook_secret, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "Default D2C Workspace",
                "demo@fraudshieldai.in",
                hash_password("demo1234"),
                "fs_live_demo_key_2026",
                "whsec_demo_secret_2026",
                datetime.utcnow().isoformat(),
            ),
        )

    conn.commit()
    conn.close()