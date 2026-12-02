import sqlite3
import hashlib
import secrets
from datetime import datetime

DB_PATH = "fraudshield.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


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

    # Safely add email/password_hash if upgrading an existing fraudshield.db
    cur.execute("PRAGMA table_info(merchants)")
    cols = {row["name"] for row in cur.fetchall()}
    if "email" not in cols:
        cur.execute("ALTER TABLE merchants ADD COLUMN email TEXT")
    if "password_hash" not in cols:
        cur.execute("ALTER TABLE merchants ADD COLUMN password_hash TEXT")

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
            created_at TEXT NOT NULL,
            FOREIGN KEY (merchant_id) REFERENCES merchants(id)
        )
    """)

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