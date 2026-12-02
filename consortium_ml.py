import os
import sqlite3
import numpy as np

try:
    import lightgbm as lgb
    HAS_LGBM = True
except ImportError:
    HAS_LGBM = False

from database import get_connection, hash_indicator

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fraudshield_lgb.txt")


def ensure_consortium_tables():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS global_consortium (
            indicator_hash TEXT PRIMARY KEY,
            indicator_type TEXT,
            total_seen INTEGER DEFAULT 1,
            decline_count INTEGER DEFAULT 0,
            approve_count INTEGER DEFAULT 0,
            distinct_merchants INTEGER DEFAULT 1,
            last_merchant_id INTEGER
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS account_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            merchant_id INTEGER,
            event_type TEXT,
            email TEXT,
            ip_address TEXT,
            ip_country TEXT,
            device_hash TEXT,
            risk_score INTEGER,
            decision TEXT,
            created_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()


ensure_consortium_tables()


def check_and_update_consortium(
    merchant_id: int,
    email: str,
    phone_hash: str,
    address_hash: str,
    device_hash: str = "",
) -> tuple[int, list[str]]:
    """Query cross-merchant hashed consortium intelligence before scoring."""
    indicators = [
        ("email", hash_indicator(email)),
        ("phone", phone_hash),
        ("address", address_hash),
        ("device", hash_indicator(device_hash) if device_hash else ""),
    ]
    conn = get_connection()
    cur = conn.cursor()
    bonus_score = 0
    reasons = []

    for ind_type, h_val in indicators:
        if not h_val:
            continue
        cur.execute("SELECT * FROM global_consortium WHERE indicator_hash = ?", (h_val,))
        row = cur.fetchone()
        if row:
            if row["decline_count"] >= 2 and row["distinct_merchants"] >= 1:
                bonus_score += 30
                reasons.append(
                    f"Global Consortium Alert: {ind_type.upper()} linked to {row['decline_count']} confirmed fraud/RTO blocks across network"
                )
            elif row["approve_count"] >= 3 and row["decline_count"] == 0:
                bonus_score -= 15
                reasons.append(
                    f"Global Consortium Trust: {ind_type.upper()} verified clean across {row['approve_count']} network orders (-15)"
                )

    conn.close()
    return bonus_score, reasons


def record_consortium_outcome(
    merchant_id: int,
    decision: str,
    email: str,
    phone_hash: str,
    address_hash: str,
    device_hash: str = "",
):
    """Feed every transaction decision back into the cross-merchant consortium."""
    is_decline = 1 if decision == "DECLINE" else 0
    is_approve = 1 if decision == "APPROVE" else 0
    indicators = [
        ("email", hash_indicator(email)),
        ("phone", phone_hash),
        ("address", address_hash),
        ("device", hash_indicator(device_hash) if device_hash else ""),
    ]

    conn = get_connection()
    cur = conn.cursor()
    for ind_type, h_val in indicators:
        if not h_val:
            continue
        cur.execute("SELECT * FROM global_consortium WHERE indicator_hash = ?", (h_val,))
        row = cur.fetchone()
        if row:
            new_merchants = row["distinct_merchants"] + (1 if row["last_merchant_id"] != merchant_id else 0)
            cur.execute(
                """
                UPDATE global_consortium
                SET total_seen = total_seen + 1,
                    decline_count = decline_count + ?,
                    approve_count = approve_count + ?,
                    distinct_merchants = ?,
                    last_merchant_id = ?
                WHERE indicator_hash = ?
                """,
                (is_decline, is_approve, new_merchants, merchant_id, h_val),
            )
        else:
            cur.execute(
                """
                INSERT INTO global_consortium
                (indicator_hash, indicator_type, total_seen, decline_count, approve_count, distinct_merchants, last_merchant_id)
                VALUES (?, ?, 1, ?, ?, 1, ?)
                """,
                (h_val, ind_type, is_decline, is_approve, merchant_id),
            )
    conn.commit()
    conn.close()


def retrain_lightgbm_model() -> dict:
    """Self-retrain LightGBM classifier on historical labeled transactions."""
    if not HAS_LGBM:
        return {"status": "skipped", "reason": "lightgbm not installed"}

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT amount, quantity, payment_method, decision FROM transactions WHERE decision IN ('APPROVE', 'DECLINE')")
    rows = cur.fetchall()
    conn.close()

    if len(rows) < 20:
        return {"status": "waiting_for_data", "samples": len(rows), "required": 20}

    X, y = [], []
    for r in rows:
        is_cod = 1.0 if "COD" in str(r["payment_method"] or "").upper() else 0.0
        X.append([float(r["amount"] or 0), float(r["quantity"] or 1), is_cod])
        y.append(1 if r["decision"] == "DECLINE" else 0)

    train_data = lgb.Dataset(np.array(X), label=np.array(y))
    params = {"objective": "binary", "metric": "binary_logloss", "verbosity": -1, "num_leaves": 15}
    model = lgb.train(params, train_data, num_boost_round=40)
    model.save_model(MODEL_PATH)
    return {"status": "trained", "samples": len(rows), "model_path": MODEL_PATH}