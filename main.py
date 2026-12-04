import os
import hmac
import hashlib
import base64
import json
import secrets
import html as html_lib
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import List, Optional

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleRequest
from googleapiclient.discovery import build

from database import USE_POSTGRES, get_connection, init_db, hash_password, verify_password
from risk_engine import score_order
from consortium_ml import (
    check_and_update_consortium,
    record_consortium_outcome,
    retrain_lightgbm_model,
)

init_db()


def ensure_plan_tier_column():
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute("ALTER TABLE merchants ADD COLUMN IF NOT EXISTS plan_tier TEXT DEFAULT 'Free Risk Audit'")
    else:
        cur.execute("PRAGMA table_info(merchants)")
        columns = [row["name"] for row in cur.fetchall()]
        if "plan_tier" not in columns:
            cur.execute("ALTER TABLE merchants ADD COLUMN plan_tier TEXT DEFAULT 'Free Risk Audit'")
    cur.execute("UPDATE merchants SET plan_tier = 'Free Risk Audit' WHERE plan_tier IS NULL OR plan_tier = 'Free Starter'")
    conn.commit()
    conn.close()


ensure_plan_tier_column()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_PATH = os.path.join(BASE_DIR, "token.json")

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
SENDER_EMAIL = "support.fraudshieldai@gmail.com"
ADMIN_NOTIFY_EMAIL = "support.fraudshieldai@gmail.com"
ADMIN_MASTER_SECRET = os.getenv("FRAUDSHIELD_ADMIN_SECRET", "fraudshield_admin_2026")

PASSWORD_RESET_OTPS = {}

app = FastAPI(title="FraudShield AI Backend", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class TransactionRequest(BaseModel):
    transaction_id: str
    full_name: str
    email: str
    phone_number: str
    card_bin: Optional[str] = ""
    card_last4: Optional[str] = ""
    ip_country: Optional[str] = "India"
    billing_address: Optional[str] = ""
    shipping_address: Optional[str] = ""
    amount: float = 0.0
    payment_method: Optional[str] = "Prepaid"
    discount_code: Optional[str] = ""
    quantity: int = 1
    order_hour: int = 14


class BulkTransactionRequest(BaseModel):
    orders: List[TransactionRequest]


class LeadRequest(BaseModel):
    store_url: str
    platform: Optional[str] = "Shopify"
    contact: str
    monthly_volume: Optional[str] = ""


class MerchantSignupRequest(BaseModel):
    store_name: str
    email: str
    password: str


class MerchantLoginRequest(BaseModel):
    email: str
    password: str


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    email: str
    otp: str
    new_password: str


class PlanUpdateRequest(BaseModel):
    plan_tier: str


class ShopifyIntegrationRequest(BaseModel):
    shop_domain: str
    shopify_access_token: str
    shopify_webhook_secret: Optional[str] = ""


class AnalystDecisionRequest(BaseModel):
    decision: str  # APPROVE | REVIEW | DECLINE
    analyst_note: Optional[str] = ""


class AccountLifecycleEvent(BaseModel):
    event_type: str  # signup | login | password_reset | loyalty_redeem
    email: str
    ip_address: Optional[str] = ""
    ip_country: Optional[str] = "India"
    device_hash: Optional[str] = ""


class ShadowSimulationRequest(BaseModel):
    decline_threshold: int
    review_threshold: int


VALID_PLANS = ("Free Risk Audit", "D2C Growth Plan", "Offline Desktop")


def send_notification_email(to_email: str, subject: str, body_text: str, html_body: Optional[str] = None):
    if not os.path.exists(TOKEN_PATH):
        print(f"[Email Skipped - token.json not found at {TOKEN_PATH}] To: {to_email}")
        return
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, GMAIL_SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(GoogleRequest())
            with open(TOKEN_PATH, "w") as token_file:
                token_file.write(creds.to_json())

        service = build("gmail", "v1", credentials=creds)

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"FraudShield AI <{SENDER_EMAIL}>"
        msg["To"] = to_email
        msg.set_content(body_text)
        if html_body:
            msg.add_alternative(html_body, subtype="html")

        raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
        res = service.users().messages().send(userId="me", body={"raw": raw_message}).execute()
        print(f"[Email Sent OK] To: {to_email} | Message ID: {res.get('id')}")
    except Exception as e:
        print(f"[Gmail API Error] To: {to_email} | Error: {e}")


def notify_developer_activity(event_type: str, store_name: str, merchant_email: str, plan_tier: str = "Free Risk Audit"):
    subject = f"[{event_type}] {store_name} ({plan_tier}) — FraudShield AI"
    text = (
        f"FraudShield AI Platform Activity Alert\n\n"
        f"Event: {event_type}\n"
        f"Store Name: {store_name}\n"
        f"Merchant Email: {merchant_email}\n"
        f"Plan Tier: {plan_tier}\n"
        f"Timestamp (UTC): {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC\n"
    )
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto; background: #0f172a; color: #f8fafc; padding: 24px; border-radius: 12px; border: 1px solid #1e293b;">
      <span style="background: #38bdf8; color: #020617; font-weight: bold; font-size: 11px; padding: 3px 8px; border-radius: 6px;">ADMIN ALERT • {event_type}</span>
      <h3 style="margin: 14px 0 8px 0; color: #ffffff;">Merchant Activity Detected</h3>
      <table style="width: 100%; border-collapse: collapse; font-size: 13px; color: #cbd5e1;">
        <tr><td style="padding: 6px 0; color: #94a3b8;">Store Name:</td><td style="padding: 6px 0; font-weight: bold; color: #ffffff;">{store_name}</td></tr>
        <tr><td style="padding: 6px 0; color: #94a3b8;">Merchant Email:</td><td style="padding: 6px 0;">{merchant_email}</td></tr>
        <tr><td style="padding: 6px 0; color: #94a3b8;">Plan Tier:</td><td style="padding: 6px 0; color: #34d399; font-weight: bold;">{plan_tier}</td></tr>
        <tr><td style="padding: 6px 0; color: #94a3b8;">Time (UTC):</td><td style="padding: 6px 0;">{datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC</td></tr>
      </table>
    </div>
    """
    send_notification_email(ADMIN_NOTIFY_EMAIL, subject, text, html)


def resolve_merchant(api_key: Optional[str]) -> int:
    key = api_key or "fs_live_demo_key_2026"
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM merchants WHERE api_key = ?", (key,))
    row = cur.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=401, detail="Invalid Merchant API Key")
    return row["id"]


@app.post("/api/merchants/signup")
def merchant_signup(req: MerchantSignupRequest, background_tasks: BackgroundTasks):
    store_name = req.store_name.strip()
    email = req.email.strip().lower()
    if len(store_name) < 2 or "@" not in email or len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Provide store name, valid email, and password (min 6 chars).")

    api_key = f"fs_live_{secrets.token_hex(12)}"
    webhook_secret = f"whsec_{secrets.token_hex(12)}"
    now = datetime.utcnow().isoformat()
    plan_tier = "Free Risk Audit"

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM merchants WHERE LOWER(email) = ?", (email,))
    if cur.fetchone():
        conn.close()
        raise HTTPException(status_code=409, detail="An account with this email already exists. Please log in.")

    cur.execute(
        """
        INSERT INTO merchants (store_name, email, password_hash, api_key, webhook_secret, plan_tier, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (store_name, email, hash_password(req.password), api_key, webhook_secret, plan_tier, now),
    )
    merchant_id = cur.lastrowid
    conn.commit()
    conn.close()

    subject = f"Welcome to FraudShield AI, {store_name}! Your Store Workspace Is Ready 🛡️"
    plain_text = (
        f"Hi {store_name},\n\n"
        f"Welcome to FraudShield AI! We're thrilled to have you on board.\n\n"
        f"Your Store Integration Credentials:\n"
        f"• Plan Tier: {plan_tier}\n"
        f"• Merchant API Key: {api_key}\n"
        f"• Webhook Secret: {webhook_secret}\n\n"
        f"Warm regards,\nThe FraudShield AI Team"
    )
    html_content = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; background-color: #0f172a; color: #f8fafc; padding: 32px; border-radius: 16px; border: 1px solid #1e293b;">
      <div style="margin-bottom: 20px;">
        <span style="background-color: #06b6d4; color: #020617; font-weight: bold; font-size: 12px; padding: 4px 10px; border-radius: 999px;">FRAUDSHIELD AI</span>
      </div>
      <h2 style="color: #ffffff; margin: 0 0 12px 0; font-size: 22px;">Welcome to FraudShield AI, {store_name}! 🛡️</h2>
      <p style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">
        We’re thrilled to have you on board and happy to help you protect your store from fraudulent orders, fake COD/RTO losses, and promo abuse.
      </p>
      <div style="background-color: #020617; border: 1px solid #1e293b; border-radius: 12px; padding: 18px; margin: 20px 0;">
        <p style="color: #38bdf8; font-weight: bold; font-size: 13px; margin: 0 0 10px 0;">Your Store Workspace Credentials:</p>
        <p style="color: #34d399; font-size: 12px; font-family: monospace; margin: 6px 0;"><strong>Plan Tier:</strong> {plan_tier}</p>
        <p style="color: #e2e8f0; font-size: 12px; font-family: monospace; margin: 6px 0;"><strong>API Key:</strong> {api_key}</p>
        <p style="color: #fbbf24; font-size: 12px; font-family: monospace; margin: 6px 0;"><strong>Webhook Secret:</strong> {webhook_secret}</p>
      </div>
      <p style="color: #e2e8f0; font-size: 14px; font-weight: bold; margin-top: 24px;">
        Warm regards,<br/>
        <span style="color: #38bdf8;">The FraudShield AI Team</span>
      </p>
    </div>
    """

    background_tasks.add_task(send_notification_email, email, subject, plain_text, html_content)
    background_tasks.add_task(notify_developer_activity, "NEW STORE SIGNUP", store_name, email, plan_tier)

    return {
        "merchant_id": merchant_id,
        "store_name": store_name,
        "email": email,
        "plan_tier": plan_tier,
        "api_key": api_key,
        "webhook_secret": webhook_secret,
    }


@app.post("/api/merchants/login")
def merchant_login(req: MerchantLoginRequest, background_tasks: BackgroundTasks):
    email = req.email.strip().lower()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM merchants WHERE LOWER(email) = ?", (email,))
    row = cur.fetchone()
    conn.close()

    if not row or not verify_password(req.password, row["password_hash"] or ""):
        raise HTTPException(status_code=401, detail="Invalid store email or password.")

    store_name = row["store_name"]
    plan_tier = row["plan_tier"] or "Free Risk Audit"
    subject = f"Welcome back to FraudShield AI, {store_name}! 🛡️"
    plain_text = f"Hi {store_name},\n\nYou have logged into your FraudShield AI Control Center ({plan_tier}).\n\nWarm regards,\nThe FraudShield AI Team"
    html_content = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; background-color: #0f172a; color: #f8fafc; padding: 32px; border-radius: 16px; border: 1px solid #1e293b;">
      <span style="background-color: #06b6d4; color: #020617; font-weight: bold; font-size: 12px; padding: 4px 10px; border-radius: 999px;">FRAUDSHIELD AI • {plan_tier.upper()}</span>
      <h2 style="color: #ffffff; margin: 16px 0 12px 0; font-size: 22px;">Welcome back to FraudShield AI, {store_name}! 🛡️</h2>
      <p style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">
        Your FraudShield AI Control Center session is active. Screen live orders, audit bulk CSV/Excel batches, or export dispute evidence anytime.
      </p>
      <p style="color: #e2e8f0; font-size: 14px; font-weight: bold; margin-top: 24px;">
        Warm regards,<br/>
        <span style="color: #38bdf8;">The FraudShield AI Team</span>
      </p>
    </div>
    """

    background_tasks.add_task(send_notification_email, email, subject, plain_text, html_content)
    background_tasks.add_task(notify_developer_activity, "MERCHANT LOGIN", store_name, email, plan_tier)

    return {
        "merchant_id": row["id"],
        "store_name": row["store_name"],
        "email": row["email"],
        "plan_tier": plan_tier,
        "api_key": row["api_key"],
        "webhook_secret": row["webhook_secret"],
    }


@app.post("/api/merchants/forgot-password")
def merchant_forgot_password(req: ForgotPasswordRequest, background_tasks: BackgroundTasks):
    email = req.email.strip().lower()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, store_name FROM merchants WHERE LOWER(email) = ?", (email,))
    merchant = cur.fetchone()
    conn.close()

    if not merchant:
        raise HTTPException(status_code=404, detail="No workspace found with that email address.")

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    PASSWORD_RESET_OTPS[email] = {
        "otp": otp_code,
        "expires": datetime.utcnow() + timedelta(minutes=10),
    }

    store_name = merchant["store_name"]
    subject = f"Your FraudShield AI Password Reset Code: {otp_code}"
    plain_text = (
        f"Hi {store_name},\n\n"
        f"Your 6-digit password reset code is: {otp_code}\n"
        f"This code expires in 10 minutes.\n\n"
        f"— The FraudShield AI Team"
    )
    html_content = f"""
    <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto; background-color: #0f172a; color: #f8fafc; padding: 28px; border-radius: 16px; border: 1px solid #1e293b;">
      <span style="background-color: #06b6d4; color: #020617; font-weight: bold; font-size: 11px; padding: 4px 10px; border-radius: 999px;">FRAUDSHIELD AI • SECURITY</span>
      <h2 style="color: #ffffff; margin: 16px 0 10px 0; font-size: 20px;">Password Reset Request</h2>
      <p style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">
        Hi <strong>{store_name}</strong>, use the 6-digit verification code below to reset your FraudShield AI workspace password. This code expires in <strong>10 minutes</strong>.
      </p>
      <div style="background-color: #020617; border: 1px solid #38bdf8; border-radius: 12px; padding: 18px; margin: 20px 0; text-align: center;">
        <span style="font-family: monospace; font-size: 30px; font-weight: bold; letter-spacing: 8px; color: #38bdf8;">{otp_code}</span>
      </div>
      <p style="color: #94a3b8; font-size: 12px;">If you didn't request this reset, ignore this message—your current password remains unchanged.</p>
    </div>
    """

    background_tasks.add_task(send_notification_email, email, subject, plain_text, html_content)
    return {"status": "otp_sent", "message": "6-digit verification code sent to your email."}


@app.post("/api/merchants/reset-password")
def merchant_reset_password(req: ResetPasswordRequest):
    email = req.email.strip().lower()
    record = PASSWORD_RESET_OTPS.get(email)

    if not record:
        raise HTTPException(status_code=400, detail="No active reset request found. Request a new code.")
    if datetime.utcnow() > record["expires"]:
        PASSWORD_RESET_OTPS.pop(email, None)
        raise HTTPException(status_code=400, detail="Verification code expired. Request a new code.")
    if req.otp.strip() != record["otp"]:
        raise HTTPException(status_code=400, detail="Invalid 6-digit verification code.")
    if len(req.new_password.strip()) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters.")

    new_hash = hash_password(req.new_password.strip())
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE merchants SET password_hash = ? WHERE LOWER(email) = ?", (new_hash, email))
    cur.execute("SELECT id, store_name, email, api_key, webhook_secret, plan_tier FROM merchants WHERE LOWER(email) = ?", (email,))
    merchant = cur.fetchone()
    conn.commit()
    conn.close()

    PASSWORD_RESET_OTPS.pop(email, None)

    return {
        "status": "password_updated",
        "merchant": {
            "id": merchant["id"],
            "store_name": merchant["store_name"],
            "email": merchant["email"],
            "plan_tier": merchant["plan_tier"] or "Free Risk Audit",
            "api_key": merchant["api_key"],
            "webhook_secret": merchant["webhook_secret"],
        },
    }


@app.post("/api/merchants/rotate-key")
def rotate_merchant_key(x_api_key: Optional[str] = Header(default=None)):
    merchant_id = resolve_merchant(x_api_key)
    new_api_key = f"fs_live_{secrets.token_hex(12)}"
    new_wh_secret = f"whsec_{secrets.token_hex(12)}"

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE merchants SET api_key = ?, webhook_secret = ? WHERE id = ?",
        (new_api_key, new_wh_secret, merchant_id),
    )
    cur.execute("SELECT store_name, email, plan_tier FROM merchants WHERE id = ?", (merchant_id,))
    row = cur.fetchone()
    conn.commit()
    conn.close()

    return {
        "merchant_id": merchant_id,
        "store_name": row["store_name"],
        "email": row["email"],
        "plan_tier": row["plan_tier"] or "Free Risk Audit",
        "api_key": new_api_key,
        "webhook_secret": new_wh_secret,
    }


@app.post("/api/analyze")
def analyze_endpoint(tx: TransactionRequest, x_api_key: Optional[str] = Header(default=None)):
    merchant_id = resolve_merchant(x_api_key)
    payload = tx.model_dump()
    result = score_order(payload, merchant_id=merchant_id)
    c_bonus, c_reasons = check_and_update_consortium(
        merchant_id, payload["email"], result["phone_hash"], result["address_hash"]
    )
    if result["fraud_type"] == "Synthetic Identity" and c_bonus < 0:
        c_bonus = 0
    result["risk_score"] = max(0, min(100, result["risk_score"] + c_bonus))
    result["reasons"].extend(c_reasons)
    if result["risk_score"] >= 65:
        result["decision"] = "DECLINE"
        result["warehouse_action"] = "HOLD / CANCEL ORDER"
    elif result["risk_score"] >= 35 and result["decision"] == "APPROVE":
        result["decision"] = "REVIEW"
        result["warehouse_action"] = "MANUAL VERIFICATION"
    record_consortium_outcome(
        merchant_id, result["decision"], payload["email"], result["phone_hash"], result["address_hash"]
    )
    now = datetime.utcnow().isoformat()

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO transactions (
            merchant_id, transaction_id, full_name, email, phone_number, phone_hash, address_hash,
            card_bin, card_last4, ip_country, billing_address, shipping_address, amount,
            payment_method, discount_code, quantity, risk_score, decision, warehouse_action,
            fraud_type, reasons, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            merchant_id,
            payload["transaction_id"],
            payload["full_name"],
            payload["email"],
            payload["phone_number"],
            result["phone_hash"],
            result["address_hash"],
            (payload["card_bin"] or "")[:6],
            (payload["card_last4"] or "")[-4:],
            payload["ip_country"],
            payload["billing_address"],
            payload["shipping_address"],
            payload["amount"],
            payload["payment_method"],
            payload["discount_code"],
            payload["quantity"],
            result["risk_score"],
            result["decision"],
            result["warehouse_action"],
            result["fraud_type"],
            json.dumps(result["reasons"]),
            now,
        ),
    )
    conn.commit()
    conn.close()

    return {
        **payload,
        "risk_score": result["risk_score"],
        "decision": result["decision"],
        "warehouse_action": result["warehouse_action"],
        "fraud_type": result["fraud_type"],
        "reasons": result["reasons"],
        "timestamp": now,
    }


@app.post("/api/analyze/bulk")
def analyze_bulk_endpoint(batch: BulkTransactionRequest, x_api_key: Optional[str] = Header(default=None)):
    merchant_id = resolve_merchant(x_api_key)
    now = datetime.utcnow().isoformat()
    results = []

    conn = get_connection()
    try:
        cur = conn.cursor()
        for tx in batch.orders:
            payload = tx.model_dump()
            result = score_order(payload, merchant_id=merchant_id)
            cur.execute(
                """
                INSERT INTO transactions (
                    merchant_id, transaction_id, full_name, email, phone_number, phone_hash, address_hash,
                    card_bin, card_last4, ip_country, billing_address, shipping_address, amount,
                    payment_method, discount_code, quantity, risk_score, decision, warehouse_action,
                    fraud_type, reasons, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    merchant_id,
                    payload["transaction_id"],
                    payload["full_name"],
                    payload["email"],
                    payload["phone_number"],
                    result["phone_hash"],
                    result["address_hash"],
                    (payload["card_bin"] or "")[:6],
                    (payload["card_last4"] or "")[-4:],
                    payload["ip_country"],
                    payload["billing_address"],
                    payload["shipping_address"],
                    payload["amount"],
                    payload["payment_method"],
                    payload["discount_code"],
                    payload["quantity"],
                    result["risk_score"],
                    result["decision"],
                    result["warehouse_action"],
                    result["fraud_type"],
                    json.dumps(result["reasons"]),
                    now,
                ),
            )
            results.append({
                **payload,
                "risk_score": result["risk_score"],
                "decision": result["decision"],
                "warehouse_action": result["warehouse_action"],
                "fraud_type": result["fraud_type"],
                "reasons": result["reasons"],
                "timestamp": now,
            })
        conn.commit()
    finally:
        conn.close()

    return {"processed": len(results), "transactions": results}

def _purge_expired_cleared_logs(cur):
    cutoff = (datetime.utcnow() - timedelta(days=30)).isoformat()
    cur.execute(
        "DELETE FROM transactions WHERE cleared_at IS NOT NULL AND cleared_at < ?",
        (cutoff,),
    )


@app.get("/api/transactions")
def list_transactions(x_api_key: Optional[str] = Header(default=None)):
    merchant_id = resolve_merchant(x_api_key)
    conn = get_connection()
    cur = conn.cursor()
    _purge_expired_cleared_logs(cur)
    conn.commit()
    cur.execute(
        """
        SELECT * FROM transactions
        WHERE merchant_id = ? AND (cleared_at IS NULL OR cleared_at = '')
        ORDER BY id DESC LIMIT 500
        """,
        (merchant_id,),
    )
    rows = []
    for r in cur.fetchall():
        item = dict(r)
        item["reasons"] = json.loads(item["reasons"] or "[]")
        item["timestamp"] = item["created_at"]
        rows.append(item)
    conn.close()
    return {"transactions": rows}


@app.post("/api/transactions/clear")
def clear_active_transactions(x_api_key: Optional[str] = Header(default=None)):
    """Archive active logs into 30-day cleared history instead of permanent deletion."""
    merchant_id = resolve_merchant(x_api_key)
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    cur = conn.cursor()
    _purge_expired_cleared_logs(cur)
    cur.execute(
        """
        UPDATE transactions
        SET cleared_at = ?
        WHERE merchant_id = ? AND (cleared_at IS NULL OR cleared_at = '')
        """,
        (now, merchant_id),
    )
    archived_count = cur.rowcount
    conn.commit()
    conn.close()
    return {"status": "archived", "archived_count": archived_count, "retention_days": 30}


@app.get("/api/transactions/archived")
def list_archived_transactions(x_api_key: Optional[str] = Header(default=None)):
    """Return cleared logs within the 30-day retention window."""
    merchant_id = resolve_merchant(x_api_key)
    conn = get_connection()
    cur = conn.cursor()
    _purge_expired_cleared_logs(cur)
    conn.commit()
    cur.execute(
        """
        SELECT * FROM transactions
        WHERE merchant_id = ? AND cleared_at IS NOT NULL AND cleared_at != ''
        ORDER BY cleared_at DESC, id DESC LIMIT 500
        """,
        (merchant_id,),
    )
    rows = []
    for r in cur.fetchall():
        item = dict(r)
        item["reasons"] = json.loads(item["reasons"] or "[]")
        item["timestamp"] = item["created_at"]
        rows.append(item)
    conn.close()
    return {"transactions": rows}


@app.post("/api/leads")
def save_lead(lead: LeadRequest, background_tasks: BackgroundTasks):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO audit_leads (store_url, platform, contact, monthly_volume, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (lead.store_url, lead.platform, lead.contact, lead.monthly_volume, datetime.utcnow().isoformat()),
    )
    conn.commit()
    conn.close()

    volume_info = f" • Vol: {lead.monthly_volume}" if lead.monthly_volume else ""
    background_tasks.add_task(
        notify_developer_activity,
        "NEW 50-ORDER AUDIT LEAD",
        f"{lead.store_url} ({lead.platform})",
        lead.contact,
        f"Lead Capture{volume_info}",
    )

    return {"status": "saved", "store_url": lead.store_url}


@app.get("/api/leads")
def get_leads(x_api_key: Optional[str] = Header(default=None)):
    resolve_merchant(x_api_key)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM audit_leads ORDER BY id DESC")
    leads = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"leads": leads}


@app.get("/api/admin/overview")
def get_admin_overview(x_admin_secret: Optional[str] = Header(default=None)):
    if not x_admin_secret or not hmac.compare_digest(x_admin_secret, ADMIN_MASTER_SECRET):
        raise HTTPException(status_code=403, detail="Invalid Admin Master Secret.")

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT
                m.id,
                m.store_name,
                m.email,
                m.api_key,
                m.created_at,
                COUNT(t.id) AS total_orders,
                COALESCE(m.plan_tier, 'Free Risk Audit') AS plan_tier,
                COALESCE(SUM(CASE WHEN t.decision = 'DECLINE' THEN t.amount ELSE 0 END), 0) AS blocked_revenue
            FROM merchants m
            LEFT JOIN transactions t ON t.merchant_id = m.id
            GROUP BY m.id
            ORDER BY m.id DESC
            """
        )
        merchants = [dict(r) for r in cur.fetchall()]

        cur.execute("SELECT * FROM audit_leads ORDER BY id DESC")
        leads = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return {
        "total_merchants": len(merchants),
        "total_leads": len(leads),
        "total_platform_orders": sum(m["total_orders"] for m in merchants),
        "total_blocked_revenue": round(sum(m["blocked_revenue"] for m in merchants), 2),
        "merchants": merchants,
        "leads": leads,
    }


@app.post("/api/admin/merchants/{merchant_id}/plan")
def update_merchant_plan(
    merchant_id: int,
    req: PlanUpdateRequest,
    background_tasks: BackgroundTasks,
    x_admin_secret: Optional[str] = Header(default=None),
):
    if not x_admin_secret or not hmac.compare_digest(x_admin_secret, ADMIN_MASTER_SECRET):
        raise HTTPException(status_code=403, detail="Invalid Admin Master Secret.")

    new_plan = req.plan_tier.strip()
    if new_plan not in VALID_PLANS:
        raise HTTPException(status_code=400, detail=f"Plan tier must be one of: {', '.join(VALID_PLANS)}")

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT store_name, email FROM merchants WHERE id = ?", (merchant_id,))
    merchant = cur.fetchone()
    if not merchant:
        conn.close()
        raise HTTPException(status_code=404, detail="Merchant not found.")

    cur.execute("UPDATE merchants SET plan_tier = ? WHERE id = ?", (new_plan, merchant_id))
    conn.commit()
    conn.close()

    store_name = merchant["store_name"]
    email = merchant["email"]

    if new_plan in ("D2C Growth Plan", "Offline Desktop"):
        subject = f"🎉 {store_name} Is Now Active on {new_plan} — FraudShield AI"
        plain_text = (
            f"Hi {store_name},\n\n"
            f"Your FraudShield AI workspace has been upgraded to the {new_plan}.\n"
            f"You now have full access to Fraud Ring link analysis, custom VIP whitelists, and warehouse dispatch exports.\n\n"
            f"Warm regards,\nThe FraudShield AI Team"
        )
        html_content = f"""
        <div style="font-family: Arial, sans-serif; max-width: 580px; margin: 0 auto; background-color: #0f172a; color: #f8fafc; padding: 28px; border-radius: 16px; border: 1px solid #1e293b;">
          <span style="background-color: #06b6d4; color: #020617; font-weight: bold; font-size: 11px; padding: 4px 10px; border-radius: 999px;">FRAUDSHIELD AI • {new_plan.upper()}</span>
          <h2 style="color: #ffffff; margin: 16px 0 10px 0; font-size: 21px;">Welcome to {new_plan}, {store_name}! 🚀</h2>
          <p style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">
            Your store workspace has been activated on <strong>{new_plan}</strong>. Enjoy up to 3,000 monthly order audits, Fraud Ring link intelligence, and 1-click warehouse dispatch exports.
          </p>
          <p style="color: #e2e8f0; font-size: 14px; font-weight: bold; margin-top: 22px;">
            Warm regards,<br/><span style="color: #38bdf8;">The FraudShield AI Team</span>
          </p>
        </div>
        """
        background_tasks.add_task(send_notification_email, email, subject, plain_text, html_content)

    background_tasks.add_task(notify_developer_activity, f"PLAN UPDATED: {new_plan.upper()}", store_name, email, new_plan)
    return {"status": "updated", "merchant_id": merchant_id, "plan_tier": new_plan}


@app.post("/api/integrations/shopify")
def save_shopify_integration(
    req: ShopifyIntegrationRequest,
    x_api_key: Optional[str] = Header(default=None),
):
    """Save a merchant's Shopify store domain, Admin API credentials, and webhook signing secret."""
    merchant_id = resolve_merchant(x_api_key)
    clean_domain = req.shop_domain.strip().lower().replace("https://", "").replace("http://", "").rstrip("/")
    if clean_domain and not clean_domain.endswith(".myshopify.com"):
        clean_domain = f"{clean_domain}.myshopify.com"

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE merchants SET shop_domain = ?, shopify_access_token = ?, shopify_webhook_secret = ? WHERE id = ?",
        (clean_domain, req.shopify_access_token.strip(), (req.shopify_webhook_secret or "").strip(), merchant_id),
    )
    conn.commit()
    conn.close()
    return {"status": "connected", "shop_domain": clean_domain}


def _get_shopify_bearer_token(shop_domain: str, raw_credential: str) -> str:
    """Support both legacy shpat_ tokens and 2026 Dev Dashboard client_id:client_secret pairs."""
    cred = (raw_credential or "").strip()
    if ":" not in cred or cred.startswith("shpat_"):
        return cred

    client_id, client_secret = cred.split(":", 1)
    token_url = f"https://{shop_domain}/admin/oauth/access_token"
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
    }).encode("utf-8")
    req = urllib.request.Request(
        token_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data.get("access_token", "")


def _shopify_api_call(shop_domain: str, access_token: str, path: str, method: str = "GET", payload: dict = None):
    try:
        resolved_token = _get_shopify_bearer_token(shop_domain, access_token)
        url = f"https://{shop_domain}/admin/api/2025-10/{path.lstrip('/')}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "X-Shopify-Access-Token": resolved_token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as http_err:
        err_body = http_err.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"{path} -> {http_err.code}: {err_body[:180]}")


def apply_shopify_risk_actions(
    merchant_id: int,
    shopify_order_id: str,
    decision: str,
    risk_score: int,
    reasons: list,
):
    """Tag risky orders in Shopify Admin and place a Fulfillment Hold on DECLINE / REVIEW."""
    decision = (decision or "APPROVE").upper()
    numeric_order_id = "".join(ch for ch in str(shopify_order_id) if ch.isdigit())
    if not numeric_order_id:
        return {"skipped": "No numeric Shopify order ID"}

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT shop_domain, shopify_access_token FROM merchants WHERE id = ?",
        (merchant_id,),
    )
    row = cur.fetchone()
    conn.close()

    if not row or not row["shop_domain"] or not row["shopify_access_token"]:
        return {"skipped": "Shopify Admin credentials not configured for this workspace"}

    shop_domain = row["shop_domain"]
    token = row["shopify_access_token"]
    actions_taken = []

    try:
        # 1. Fetch existing order tags and append FraudShield tag + risk note
        order_resp = _shopify_api_call(shop_domain, token, f"orders/{numeric_order_id}.json", "GET")
        existing_tags = order_resp.get("order", {}).get("tags", "")
        tag_list = [t.strip() for t in existing_tags.split(",") if t.strip()]
        new_tag = f"FraudShield-{decision}"
        if new_tag not in tag_list:
            tag_list.append(new_tag)

        reason_summary = "; ".join(str(r) for r in (reasons or [])[:3]) or "Automated telemetry check"
        _shopify_api_call(
            shop_domain,
            token,
            f"orders/{numeric_order_id}.json",
            "PUT",
            {
                "order": {
                    "id": int(numeric_order_id),
                    "tags": ", ".join(tag_list),
                    "note": f"[FraudShield AI] Decision: {decision} (Score: {risk_score}/100) — {reason_summary}",
                }
            },
        )
        actions_taken.append(f"Tagged {new_tag}")

        # 2. If DECLINE or REVIEW, place a Fulfillment Hold on open fulfillment orders
        if decision in ("DECLINE", "REVIEW"):
            fo_resp = _shopify_api_call(
                shop_domain, token, f"orders/{numeric_order_id}/fulfillment_orders.json", "GET"
            )
            for fo in fo_resp.get("fulfillment_orders", []):
                if fo.get("status") in ("open", "scheduled"):
                    fo_id = fo["id"]
                    _shopify_api_call(
                        shop_domain,
                        token,
                        f"fulfillment_orders/{fo_id}/hold.json",
                        "POST",
                        {
                            "fulfillment_hold": {
                                "reason": "high_risk_of_fraud",
                                "reason_notes": f"FraudShield AI {decision} (Score {risk_score}/100): {reason_summary}"[:250],
                            }
                        },
                    )
                    actions_taken.append(f"Held FulfillmentOrder #{fo_id}")

        return {"status": "ok", "actions": actions_taken}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


def release_shopify_order_hold(
    merchant_id: int,
    shopify_order_id: str,
    analyst_note: str = "",
):
    """Release on_hold fulfillment orders in Shopify and swap tag to FraudShield-APPROVE."""
    numeric_order_id = "".join(ch for ch in str(shopify_order_id or "") if ch.isdigit())
    if not numeric_order_id:
        return {"skipped": "No numeric Shopify order ID stored for this transaction"}

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT shop_domain, shopify_access_token FROM merchants WHERE id = ?",
        (merchant_id,),
    )
    row = cur.fetchone()
    conn.close()

    if not row or not row["shop_domain"] or not row["shopify_access_token"]:
        return {"skipped": "Shopify Admin credentials not configured for this workspace"}

    shop_domain = row["shop_domain"]
    token = row["shopify_access_token"]
    actions_taken = []

    try:
        # 1. Replace FraudShield-DECLINE / FraudShield-REVIEW tag with FraudShield-APPROVE
        order_resp = _shopify_api_call(shop_domain, token, f"orders/{numeric_order_id}.json", "GET")
        existing_tags = order_resp.get("order", {}).get("tags", "")
        tag_list = [
            t.strip()
            for t in existing_tags.split(",")
            if t.strip() and t.strip() not in ("FraudShield-DECLINE", "FraudShield-REVIEW")
        ]
        if "FraudShield-APPROVE" not in tag_list:
            tag_list.append("FraudShield-APPROVE")

        note_detail = analyst_note.strip() or "Analyst verified order and cleared hold"
        _shopify_api_call(
            shop_domain,
            token,
            f"orders/{numeric_order_id}.json",
            "PUT",
            {
                "order": {
                    "id": int(numeric_order_id),
                    "tags": ", ".join(tag_list),
                    "note": f"[FraudShield AI] Analyst Override: APPROVE — {note_detail}",
                }
            },
        )
        actions_taken.append("Tagged FraudShield-APPROVE")

        # 2. Release any on_hold fulfillment orders so warehouse can ship
        fo_resp = _shopify_api_call(
            shop_domain, token, f"orders/{numeric_order_id}/fulfillment_orders.json", "GET"
        )
        for fo in fo_resp.get("fulfillment_orders", []):
            if fo.get("status") == "on_hold":
                fo_id = fo["id"]
                _shopify_api_call(
                    shop_domain,
                    token,
                    f"fulfillment_orders/{fo_id}/release_hold.json",
                    "POST",
                    {},
                )
                actions_taken.append(f"Released hold on FulfillmentOrder #{fo_id}")

        return {"status": "ok", "actions": actions_taken}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


@app.post("/api/transactions/{transaction_id}/decision")
def override_transaction_decision(
    transaction_id: str,
    req: AnalystDecisionRequest,
    x_api_key: Optional[str] = Header(default=None),
):
    """Update transaction decision from analyst modal and auto-release or apply Shopify holds."""
    merchant_id = resolve_merchant(x_api_key)
    new_decision = (req.decision or "APPROVE").strip().upper()
    if new_decision not in ("APPROVE", "REVIEW", "DECLINE"):
        raise HTTPException(status_code=400, detail="Decision must be APPROVE, REVIEW, or DECLINE.")

    warehouse_action = (
        "SHIP IMMEDIATELY"
        if new_decision == "APPROVE"
        else "MANUAL VERIFICATION"
        if new_decision == "REVIEW"
        else "HOLD / CANCEL ORDER"
    )
    note_text = (req.analyst_note or "").strip() or f"Manually set to {new_decision} by analyst."

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, shopify_order_id, risk_score, reasons, email, phone_hash, address_hash
        FROM transactions
        WHERE merchant_id = ? AND transaction_id = ?
        ORDER BY id DESC LIMIT 1
        """,
        (merchant_id, transaction_id.strip()),
    )
    tx = cur.fetchone()
    if not tx:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Transaction '{transaction_id}' not found.")

    shopify_sync = {"skipped": "No linked Shopify order ID"}
    shopify_oid = tx["shopify_order_id"] or ""
    if shopify_oid:
        if new_decision == "APPROVE":
            shopify_sync = release_shopify_order_hold(merchant_id, shopify_oid, note_text)
        else:
            reasons_list = json.loads(tx["reasons"] or "[]") if tx["reasons"] else [note_text]
            shopify_sync = apply_shopify_risk_actions(
                merchant_id, shopify_oid, new_decision, int(tx["risk_score"] or 0), reasons_list
            )

    sync_label = (
        ", ".join(shopify_sync.get("actions", []))
        if shopify_sync.get("status") == "ok"
        else shopify_sync.get("detail") or shopify_sync.get("skipped") or ""
    )

    cur.execute(
        """
        UPDATE transactions
        SET decision = ?, warehouse_action = ?, analyst_note = ?, shopify_sync_status = ?
        WHERE id = ?
        """,
        (new_decision, warehouse_action, note_text, sync_label, tx["id"]),
    )
    conn.commit()
    conn.close()

    record_consortium_outcome(
        merchant_id, new_decision, tx["email"] or "", tx["phone_hash"] or "", tx["address_hash"] or ""
    )

    return {
        "status": "updated",
        "transaction_id": transaction_id,
        "decision": new_decision,
        "warehouse_action": warehouse_action,
        "analyst_note": note_text,
        "shopify_sync": shopify_sync,
    }


@app.post("/api/webhook/shopify")
async def shopify_webhook(
    request: Request,
    api_key: Optional[str] = None,
    x_api_key: Optional[str] = Header(default=None),
    x_shopify_hmac_sha256: Optional[str] = Header(default=None),
):
    resolved_key: Optional[str] = api_key or x_api_key
    merchant_id = resolve_merchant(resolved_key)
    raw_body = await request.body()

    if x_shopify_hmac_sha256:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT webhook_secret, shopify_webhook_secret, shopify_access_token FROM merchants WHERE id = ?",
            (merchant_id,),
        )
        m_row = cur.fetchone()
        conn.close()

        candidate_secrets = []
        if m_row:
            if m_row.get("shopify_webhook_secret"):
                candidate_secrets.append(m_row["shopify_webhook_secret"].strip())
            if m_row.get("shopify_access_token") and ":" in m_row["shopify_access_token"]:
                candidate_secrets.append(m_row["shopify_access_token"].split(":", 1)[1].strip())
            if m_row.get("webhook_secret"):
                candidate_secrets.append(m_row["webhook_secret"].strip())

        valid_hmac = any(
            hmac.compare_digest(
                base64.b64encode(hmac.new(sec.encode("utf-8"), raw_body, hashlib.sha256).digest()).decode("utf-8"),
                x_shopify_hmac_sha256,
            )
            for sec in candidate_secrets
            if sec
        )
        if not valid_hmac:
            raise HTTPException(status_code=401, detail="Invalid Shopify HMAC signature")

    order = json.loads(raw_body.decode("utf-8"))
    shipping = order.get("shipping_address") or {}
    billing = order.get("billing_address") or {}
    customer = order.get("customer") or {}

    raw_name = str(order.get("name") or order.get("id") or "SHOP-ORD")
    if raw_name == "#9999":
        raw_name = f"#9999-{datetime.utcnow().strftime('%H%M%S')}"

    tx_req = TransactionRequest(
        transaction_id=raw_name,
        full_name=f"{customer.get('first_name', '')} {customer.get('last_name', '')}".strip() or shipping.get("name", "Unknown"),
        email=order.get("email") or customer.get("email") or "",
        phone_number=shipping.get("phone") or order.get("phone") or "",
        ip_country=shipping.get("country") or "India",
        billing_address=f"{billing.get('address1', '')}, {billing.get('city', '')} {billing.get('zip', '')}".strip(", "),
        shipping_address=f"{shipping.get('address1', '')}, {shipping.get('city', '')} {shipping.get('zip', '')}".strip(", "),
        amount=float(order.get("total_price") or 0),
        payment_method="COD" if "cod" in str(order.get("gateway", "")).lower() else "Prepaid",
        discount_code=(order.get("discount_codes") or [{}])[0].get("code", "") if order.get("discount_codes") else "",
        quantity=sum(int(item.get("quantity", 1)) for item in (order.get("line_items") or [])) or 1,
    )

    result = analyze_endpoint(tx_req, x_api_key=resolved_key)

    # Persist Shopify's numeric order ID and trigger auto-tagging & fulfillment hold
    shopify_numeric_id = str(order.get("id") or "")
    if shopify_numeric_id and isinstance(result, dict):
        sync_res = apply_shopify_risk_actions(
            merchant_id=merchant_id,
            shopify_order_id=shopify_numeric_id,
            decision=result.get("decision", "APPROVE"),
            risk_score=int(result.get("risk_score", 0)),
            reasons=result.get("reasons") or [],
        )
        result["shopify_sync"] = sync_res
        sync_label = (
            ", ".join(sync_res.get("actions", []))
            if sync_res.get("status") == "ok"
            else sync_res.get("detail") or sync_res.get("skipped") or ""
        )

        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE transactions
            SET shopify_order_id = ?, shopify_sync_status = ?
            WHERE id = (
                SELECT id FROM transactions
                WHERE merchant_id = ? AND transaction_id = ?
                ORDER BY id DESC LIMIT 1
            )
            """,
            (shopify_numeric_id, sync_label, merchant_id, tx_req.transaction_id),
        )
        conn.commit()
        conn.close()

    return result


@app.post("/api/events/account")
def evaluate_account_lifecycle(evt: AccountLifecycleEvent, x_api_key: Optional[str] = Header(default=None)):
    """Riskified Account Intelligence equivalent: protects signups, logins & resets from ATO."""
    merchant_id = resolve_merchant(x_api_key)
    score = 0
    reasons = []

    email = evt.email.strip().lower()
    if any(d in email for d in ("yopmail.com", "tempmail.com", "mailinator.com")):
        score += 45
        reasons.append("Disposable email used on account lifecycle event")

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ip_country, device_hash FROM account_events
        WHERE merchant_id = ? AND email = ? ORDER BY id DESC LIMIT 1
        """,
        (merchant_id, email),
    )
    prev = cur.fetchone()
    if prev:
        if prev["ip_country"] and evt.ip_country and prev["ip_country"].lower() != evt.ip_country.lower():
            score += 40
            reasons.append(f"Impossible travel / geo shift: {prev['ip_country']} -> {evt.ip_country}")
        if prev["device_hash"] and evt.device_hash and prev["device_hash"] != evt.device_hash:
            score += 20
            reasons.append("New unrecognized device fingerprint on sensitive account action")

    decision = "BLOCK" if score >= 65 else "STEP_UP_OTP" if score >= 35 else "ALLOW"
    now = datetime.utcnow().isoformat()
    cur.execute(
        """
        INSERT INTO account_events (merchant_id, event_type, email, ip_address, ip_country, device_hash, risk_score, decision, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (merchant_id, evt.event_type, email, evt.ip_address, evt.ip_country, evt.device_hash, score, decision, now),
    )
    conn.commit()
    conn.close()

    return {"event_type": evt.event_type, "email": email, "risk_score": score, "decision": decision, "reasons": reasons}


@app.post("/api/ml/retrain")
def trigger_ml_retrain(x_admin_secret: Optional[str] = Header(default=None)):
    if not x_admin_secret or not hmac.compare_digest(x_admin_secret, ADMIN_MASTER_SECRET):
        raise HTTPException(status_code=403, detail="Invalid Admin Master Secret.")
    return retrain_lightgbm_model()


@app.post("/api/rules/shadow-simulate")
def shadow_simulate_rules(
    req: ShadowSimulationRequest,
    x_api_key: Optional[str] = Header(default=None),
):
    """Replay historical merchant transactions under proposed thresholds without mutating production data."""
    if req.review_threshold >= req.decline_threshold:
        raise HTTPException(
            status_code=400,
            detail="Review threshold must be lower than Decline threshold.",
        )

    merchant_id = resolve_merchant(x_api_key)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT transaction_id, full_name, amount, payment_method, risk_score, decision
        FROM transactions
        WHERE merchant_id = ?
        ORDER BY id DESC
        LIMIT 500
        """,
        (merchant_id,),
    )
    rows = cur.fetchall()
    conn.close()

    total = len(rows)
    live_counts = {"APPROVE": 0, "REVIEW": 0, "DECLINE": 0}
    shadow_counts = {"APPROVE": 0, "REVIEW": 0, "DECLINE": 0}
    live_approved_gmv = 0.0
    shadow_approved_gmv = 0.0
    flipped_orders = []

    for r in rows:
        score = int(r["risk_score"] or 0)
        amount = float(r["amount"] or 0.0)
        old_dec = (r["decision"] or "APPROVE").upper()
        if old_dec not in live_counts:
            live_counts[old_dec] = 0
        live_counts[old_dec] += 1
        if old_dec == "APPROVE":
            live_approved_gmv += amount

        if score >= req.decline_threshold:
            new_dec = "DECLINE"
        elif score >= req.review_threshold:
            new_dec = "REVIEW"
        else:
            new_dec = "APPROVE"

        shadow_counts[new_dec] += 1
        if new_dec == "APPROVE":
            shadow_approved_gmv += amount

        if old_dec != new_dec and len(flipped_orders) < 15:
            flipped_orders.append(
                {
                    "transaction_id": r["transaction_id"],
                    "full_name": r["full_name"] or "Customer",
                    "amount": amount,
                    "payment_method": r["payment_method"] or "Prepaid",
                    "risk_score": score,
                    "live_decision": old_dec,
                    "shadow_decision": new_dec,
                }
            )

    return {
        "total_evaluated": total,
        "live_counts": live_counts,
        "shadow_counts": shadow_counts,
        "live_approved_gmv": round(live_approved_gmv, 2),
        "shadow_approved_gmv": round(shadow_approved_gmv, 2),
        "gmv_delta": round(shadow_approved_gmv - live_approved_gmv, 2),
        "flipped_count": sum(
            1
            for r in rows
            if (r["decision"] or "APPROVE").upper()
            != (
                "DECLINE"
                if int(r["risk_score"] or 0) >= req.decline_threshold
                else "REVIEW"
                if int(r["risk_score"] or 0) >= req.review_threshold
                else "APPROVE"
            )
        ),
        "flipped_orders": flipped_orders,
    }


@app.get("/api/disputes/generate-pack", response_class=HTMLResponse)
def generate_dispute_pack(
    transaction_id: str,
    x_api_key: Optional[str] = Header(default=None),
    api_key: Optional[str] = None,
):
    """Generate a printable Visa/Mastercard/UPI chargeback representment dossier for an order."""
    effective_key = x_api_key or api_key
    merchant_id = resolve_merchant(effective_key)

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT store_name, email FROM merchants WHERE id = ?", (merchant_id,))
    merchant = cur.fetchone()
    store_name = merchant["store_name"] if merchant else "Merchant Workspace"

    cur.execute(
        """
        SELECT * FROM transactions
        WHERE merchant_id = ? AND transaction_id = ?
        ORDER BY id DESC LIMIT 1
        """,
        (merchant_id, transaction_id.strip()),
    )
    tx = cur.fetchone()
    conn.close()

    if not tx:
        raise HTTPException(status_code=404, detail=f"Order '{transaction_id}' not found in workspace.")

    raw_reasons = tx["reasons"] or "[]"
    try:
        reasons_list = json.loads(raw_reasons) if isinstance(raw_reasons, str) else list(raw_reasons)
    except Exception:
        reasons_list = [str(raw_reasons)] if raw_reasons else []

    if not reasons_list:
        reasons_list = ["No anomalous fraud velocity or identity mismatch signals detected at checkout."]

    billing_addr = (tx["billing_address"] or "").strip()
    shipping_addr = (tx["shipping_address"] or "").strip()
    avs_match = (
        "EXACT MATCH (Billing & Shipping Identical)"
        if billing_addr and billing_addr.lower() == shipping_addr.lower()
        else "PARTIAL / DISTINCT SHIPPING ADDRESS"
    )
    generated_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

    reasons_html = "".join(
        f"<li style='margin-bottom:6px;'>{html_lib.escape(str(r))}</li>" for r in reasons_list
    )

    dossier_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Chargeback Representment Pack — {html_lib.escape(tx['transaction_id'])}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #0f172a; background: #f8fafc; margin: 0; padding: 32px; }}
    .sheet {{ max-width: 820px; margin: 0 auto; background: #ffffff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 36px; box-shadow: 0 4px 20px rgba(15,23,42,0.06); }}
    .header {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #0f172a; padding-bottom: 18px; margin-bottom: 24px; }}
    .badge {{ display: inline-block; padding: 4px 10px; border-radius: 6px; font-size: 12px; font-weight: 700; background: #e0e7ff; color: #1e40af; }}
    h1 {{ font-size: 20px; margin: 6px 0 4px; }}
    h2 {{ font-size: 14px; text-transform: uppercase; letter-spacing: 0.06em; color: #334155; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; margin-top: 26px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 13px; }}
    th, td {{ text-align: left; padding: 9px 12px; border: 1px solid #e2e8f0; }}
    th {{ background: #f1f5f9; width: 34%; color: #334155; font-weight: 600; }}
    .print-bar {{ max-width: 820px; margin: 0 auto 14px; display: flex; justify-content: flex-end; gap: 10px; }}
    .btn {{ background: #0f172a; color: #fff; border: none; padding: 9px 16px; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; }}
    @media print {{ .print-bar {{ display: none; }} body {{ background: #fff; padding: 0; }} .sheet {{ border: none; box-shadow: none; }} }}
  </style>
</head>
<body>
  <div class="print-bar">
    <button class="btn" onclick="window.print()">Print / Save as PDF Evidence Pack</button>
  </div>
  <div class="sheet">
    <div class="header">
      <div>
        <span class="badge">DISPUTE REPRESENTMENT EVIDENCE DOSSIER</span>
        <h1>Order {html_lib.escape(tx['transaction_id'])} — Compelling Evidence Summary</h1>
        <div style="font-size:13px;color:#475569;">Merchant: <strong>{html_lib.escape(store_name)}</strong> • Generated: {generated_at}</div>
      </div>
      <div style="text-align:right;font-size:13px;">
        <div><strong>Risk Score:</strong> {int(tx['risk_score'] or 0)} / 100</div>
        <div><strong>Engine Decision:</strong> {html_lib.escape(tx['decision'] or 'APPROVE')}</div>
        <div><strong>Fulfillment Status:</strong> {html_lib.escape(tx['warehouse_action'] or 'SHIP IMMEDIATELY')}</div>
      </div>
    </div>

    <h2>1. Transaction &amp; Payment Instrument Verification</h2>
    <table>
      <tr><th>Transaction / Order ID</th><td>{html_lib.escape(tx['transaction_id'])}</td></tr>
      <tr><th>Order Timestamp (UTC)</th><td>{html_lib.escape(str(tx['created_at']))}</td></tr>
      <tr><th>Disputed Amount &amp; Qty</th><td>INR {float(tx['amount'] or 0):,.2f} ({int(tx['quantity'] or 1)} item(s))</td></tr>
      <tr><th>Payment Method &amp; Card BIN</th><td>{html_lib.escape(tx['payment_method'] or 'Prepaid')} • BIN {html_lib.escape(tx['card_bin'] or 'N/A')} • Last 4: {html_lib.escape(tx['card_last4'] or 'N/A')}</td></tr>
      <tr><th>Promo / Discount Code</th><td>{html_lib.escape(tx['discount_code'] or 'None applied')}</td></tr>
    </table>

    <h2>2. Cardholder Identity, Geolocation &amp; AVS Consistency</h2>
    <table>
      <tr><th>Cardholder / Recipient Name</th><td>{html_lib.escape(tx['full_name'] or 'N/A')}</td></tr>
      <tr><th>Verified Email &amp; Phone</th><td>{html_lib.escape(tx['email'] or 'N/A')} • {html_lib.escape(tx['phone_number'] or 'N/A')}</td></tr>
      <tr><th>Checkout IP Country</th><td>{html_lib.escape(tx['ip_country'] or 'IN')}</td></tr>
      <tr><th>Billing Address</th><td>{html_lib.escape(billing_addr or 'N/A')}</td></tr>
      <tr><th>Shipping Address</th><td>{html_lib.escape(shipping_addr or 'N/A')}</td></tr>
      <tr><th>Address Verification (AVS)</th><td><strong>{avs_match}</strong></td></tr>
      <tr><th>Consortium SHA-256 Phone Hash</th><td style="font-family:monospace;font-size:11px;">{html_lib.escape(tx['phone_hash'] or 'N/A')}</td></tr>
    </table>

    <h2>3. Automated Risk Telemetry &amp; Fraud Signal Audit</h2>
    <ul style="font-size:13px;color:#1e293b;padding-left:20px;margin-top:10px;">
      {reasons_html}
    </ul>

    <h2>4. Merchant Analyst Investigation Notes</h2>
    <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px;font-size:13px;color:#334155;">
      {html_lib.escape(tx['analyst_note'] or 'Order passed automated FraudShield AI telemetry screening prior to fulfillment.')}
    </div>

    <p style="margin-top:24px;font-size:11px;color:#64748b;border-top:1px solid #e2e8f0;padding-top:12px;">
      Compiled by FraudShield AI Dispute Representment Engine for issuer/acquirer submission (Visa Compelling Evidence 3.0 / Mastercard First-Party Trust / NPCI UPI Dispute Standards).
    </p>
  </div>
</body>
</html>"""
    return HTMLResponse(content=dossier_html)


@app.get("/beacon.js", include_in_schema=False)
def serve_beacon_js():
    return FileResponse(os.path.join(BASE_DIR, "beacon.js"), media_type="application/javascript")


@app.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
def robots_txt(request: Request):
    base_url = str(request.base_url).rstrip("/")
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Allow: /index.html\n"
        "Disallow: /api/\n"
        "Disallow: /fd.html\n"
        f"Sitemap: {base_url}/sitemap.xml\n"
    )


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml(request: Request):
    base_url = str(request.base_url).rstrip("/")
    lastmod = datetime.utcnow().strftime("%Y-%m-%d")
    xml_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>{base_url}/</loc>
    <lastmod>{lastmod}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>{base_url}/index.html</loc>
    <lastmod>{lastmod}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.9</priority>
  </url>
</urlset>"""
    return Response(content=xml_content, media_type="application/xml")


@app.get("/", include_in_schema=False)
def root_landing():
    return FileResponse(os.path.join(BASE_DIR, "index.html"))


app.mount("/", StaticFiles(directory=BASE_DIR, html=True), name="static")