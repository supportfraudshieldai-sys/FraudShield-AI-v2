import ipaddress
import re
import dns.resolver
from database import get_connection, hash_indicator

TYPOSQUAT_DOMAINS = {
    "outook.com": "outlook.com",
    "gmai.com": "gmail.com",
    "gmial.com": "gmail.com",
    "yaho.com": "yahoo.com",
    "hotmial.com": "hotmail.com",
}

DISPOSABLE_DOMAINS = {
    "yopmail.com", "tempmail.com", "guerrillamail.com", "10minutemail.com", "mailinator.com", "trashmail.com", "fakeinbox.com"
}

TRUSTED_EMAIL_PROVIDERS = {
    "gmail.com", "outlook.com", "yahoo.com", "yahoo.co.in",
    "hotmail.com", "icloud.com", "proton.me", "protonmail.com",
    "live.com", "rediffmail.com"
}

HIGH_RISK_COUNTRIES = {"nigeria", "ghana", "north korea", "iran", "syria"}

# Verhoeff checksum tables for 12-digit Aadhaar validation
_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def is_valid_verhoeff(num_str: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(num_str)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def check_email_mx(domain: str) -> bool:
    """Verify if the email domain has real MX mail servers via DNS."""
    if not domain or "." not in domain:
        return False
    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=2.0)
        return len(answers) > 0
    except Exception:
        return False


def validate_ip_signal(ip_address: str, ip_country: str, billing: str) -> tuple[int, list[str], list[str]]:
    score = 0
    reasons = []
    typologies = []
    ip_clean = (ip_address or "").strip()

    if ip_clean:
        try:
            ip_obj = ipaddress.ip_address(ip_clean)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_reserved or ip_obj.is_unspecified:
                score += 35
                reasons.append(f"Spoofed or non-public IP address ({ip_clean})")
                typologies.append("ATO / Geolocation")
        except ValueError:
            score += 30
            reasons.append(f"Malformed IP address format ({ip_clean})")
            typologies.append("Synthetic Identity")

    if ip_country.lower() in HIGH_RISK_COUNTRIES:
        score += 35
        reasons.append(f"High-risk IP geolocation ({ip_country})")
        typologies.append("ATO / Geolocation")

    is_india_billing = bool(re.search(r"\b\d{6}\b", billing)) or "india" in billing.lower()
    if is_india_billing and ip_country and ip_country.lower() not in {"india", "in"}:
        score += 35
        reasons.append(f"IP geolocation mismatch: Indian billing address ordered from {ip_country} IP")
        typologies.append("ATO / Geolocation")

    return score, reasons, typologies


def validate_pan_or_aadhaar(kyc_id: str, full_name: str = "") -> tuple[int, list[str], list[str]]:
    clean = re.sub(r"\s+", "", kyc_id or "").upper()
    if not clean:
        return 0, [], []

    # Indian PAN: 5 letters + 4 digits + 1 letter
    if re.match(r"^[A-Z]{5}[0-9]{4}[A-Z]$", clean):
        valid_entity_codes = set("PCHFATBLJG")
        if clean[3] not in valid_entity_codes:
            return 45, [f"Invalid PAN entity code ('{clean[3]}') at 4th character"], ["Document Forgery / KYC Fraud"]
        name_parts = [p for p in re.split(r"\s+", full_name.strip().upper()) if p]
        if clean[3] == "P" and len(name_parts) >= 2:
            surname_initial = name_parts[-1][0]
            if clean[4] != surname_initial:
                return 35, [f"PAN 5th character ('{clean[4]}') does not match surname initial ('{surname_initial}')"], ["Document Forgery / KYC Fraud"]
        return 0, [], []

    # Indian Aadhaar: 12 digits + valid prefix + Verhoeff checksum
    if re.match(r"^\d{12}$", clean):
        if clean[0] in {"0", "1"} or len(set(clean)) <= 2:
            return 45, ["Invalid Aadhaar prefix or repeated dummy digits"], ["Document Forgery / KYC Fraud"]
        if not is_valid_verhoeff(clean):
            return 45, ["Aadhaar failed Verhoeff cryptographic checksum (fabricated/mistyped ID)"], ["Document Forgery / KYC Fraud"]
        return 0, [], []

    return 45, ["Invalid PAN (10-char) or Aadhaar (12-digit) format"], ["Document Forgery / KYC Fraud"]


def score_order(tx: dict, merchant_id: int = 1) -> dict:
    score = 0
    reasons = []
    typologies = []

    name = (tx.get("full_name") or "").strip()
    email = (tx.get("email") or "").strip().lower()
    phone = re.sub(r"\D", "", str(tx.get("phone_number") or ""))
    last10 = phone[-10:]
    card_bin = re.sub(r"\D", "", str(tx.get("card_bin") or ""))[:6]
    card_last4 = re.sub(r"\D", "", str(tx.get("card_last4") or ""))[-4:]
    ip_address = (tx.get("ip_address") or "").strip()
    ip_country = (tx.get("ip_country") or "India").strip()
    kyc_id = (tx.get("kyc_id_number") or "").strip()
    billing = (tx.get("billing_address") or "").strip()
    shipping = (tx.get("shipping_address") or "").strip()
    amount = float(tx.get("amount") or 0)
    payment_method = (tx.get("payment_method") or "Prepaid").strip()
    discount_code = (tx.get("discount_code") or "").strip().upper()
    quantity = int(tx.get("quantity") or 1)
    order_hour = int(tx.get("order_hour") or 14)

    # 1. Synthetic Identity: Name & Email
    if re.search(r"\b(test|fake|dummy|user|qwerty|asdf)\b", name, re.I) or len(name) < 3:
        score += 30
        reasons.append("Synthetic/placeholder buyer name detected")
        typologies.append("Synthetic Identity")

    if "@" in email:
        handle, domain = email.split("@", 1)
        if domain in TYPOSQUAT_DOMAINS:
            score += 30
            reasons.append(f"Typosquatted email domain '{domain}' (likely '{TYPOSQUAT_DOMAINS[domain]}')")
            typologies.append("Synthetic Identity")
        elif domain in DISPOSABLE_DOMAINS:
            score += 40
            reasons.append(f"Disposable throwaway email domain '{domain}'")
            typologies.append("Synthetic Identity")
        elif domain not in TRUSTED_EMAIL_PROVIDERS and not check_email_mx(domain):
            score += 25
            reasons.append(f"Email domain '{domain}' has no valid DNS MX mail records")
            typologies.append("Synthetic Identity")

        # Allow real Indian mobile numbers (e.g. name9876543210@gmail.com) & birth years (1950-2010)
        trailing = re.search(r"(\d+)$", handle)
        if trailing:
            d_str = trailing.group(1)
            is_birth_year = len(d_str) == 4 and 1950 <= int(d_str) <= 2010
            is_indian_mobile = len(d_str) == 10 and d_str[0] in "6789" and len(set(d_str)) > 2
            matches_order_phone = bool(last10) and d_str == last10

            if not (is_birth_year or is_indian_mobile or matches_order_phone):
                if domain not in TRUSTED_EMAIL_PROVIDERS or len(d_str) >= 5:
                    score += 20
                    reasons.append("Suspicious trailing digit pattern in email handle")
                    typologies.append("Synthetic Identity")
    else:
        score += 35
        reasons.append("Malformed email address")
        typologies.append("Synthetic Identity")

    # 2. Phone Validation (Indian mobile prefix & repeating/sequential dummy digits)
    if (
        len(last10) < 10
        or not re.match(r"^[6-9]", last10)
        or len(set(last10)) <= 2
        or re.search(r"(\d)\1{4,}", last10)
        or last10 in {"1234567890", "0123456789", "9876543210"}
    ):
        score += 25
        reasons.append("Invalid Indian mobile prefix or fake/repeated phone digits")
        typologies.append("Synthetic Identity")

    # 3. IP Address & Geolocation Validation
    ip_score, ip_reasons, ip_typos = validate_ip_signal(ip_address, ip_country, billing)
    score += ip_score
    reasons.extend(ip_reasons)
    typologies.extend(ip_typos)

    # 4. Indian PAN / Aadhaar KYC Validation
    kyc_score, kyc_reasons, kyc_typos = validate_pan_or_aadhaar(kyc_id, name)
    score += kyc_score
    reasons.extend(kyc_reasons)
    typologies.extend(kyc_typos)

    # 5. D2C Cash-on-Delivery (COD) & RTO Intelligence
    if "COD" in payment_method.upper() or "CASH" in payment_method.upper():
        if amount >= 2500:
            score += 15
            reasons.append(f"High-value COD order ({amount:,.2f}) — requires WhatsApp/IVR confirmation")
            typologies.append("COD / RTO Risk")
        if not re.search(r"\b\d{6}\b", shipping) or len(shipping) < 18:
            score += 20
            reasons.append("High RTO risk: incomplete COD address or missing 6-digit PIN code")
            typologies.append("COD / RTO Risk")
        if quantity >= 4:
            score += 25
            reasons.append(f"Bulk COD quantity ({quantity} units) — elevated sabotage/reseller RTO risk")
            typologies.append("COD / RTO Risk")

    # 6. Behavioral & BIN Mismatch
    if card_bin.startswith("4111") and ip_country.lower() not in {"india", "usa", "united states"}:
        score += 25
        reasons.append(f"Card BIN ({card_bin}) country mismatch with IP location ({ip_country})")
        typologies.append("ATO / BIN Mismatch")

    if 1 <= order_hour <= 4 and amount >= 500:
        score += 15
        reasons.append(f"Late-night high-value checkout ({order_hour}:00 hrs)")
        typologies.append("ATO / Behavioral")

    if billing and shipping and billing.lower() != shipping.lower() and amount >= 1000:
        score += 15
        reasons.append("Billing and shipping addresses differ on high-value order")

    # 7. Database Link Graph & Repeat Customer Trust Lift
    phone_hash = hash_indicator(last10)
    address_hash = hash_indicator(shipping)

    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        """
        SELECT COUNT(*) as cnt FROM transactions
        WHERE merchant_id = ? AND decision = 'APPROVE' AND (LOWER(email) = ? OR (phone_hash != '' AND phone_hash = ?))
        """,
        (merchant_id, email, phone_hash),
    )
    prior_approved = cur.fetchone()["cnt"]
    if prior_approved >= 2:
        score -= 25
        reasons.append(f"Loyal verified shopper ({prior_approved} prior approved orders) — Trust Lift (-25)")

    if address_hash:
        cur.execute(
            """
            SELECT COUNT(DISTINCT LOWER(email)) as acct_cnt FROM transactions
            WHERE merchant_id = ? AND address_hash = ? AND LOWER(email) != ?
            """,
            (merchant_id, address_hash, email),
        )
        linked_accts = cur.fetchone()["acct_cnt"]
        if linked_accts >= 1:
            score += 35
            reasons.append(f"Fraud Ring Alert: Shipping address linked to {linked_accts} other distinct buyer account(s)")
            typologies.append("Fraud Ring")

    if discount_code and re.search(r"WELCOME|FIRST|NEW|FLAT", discount_code):
        cur.execute(
            """
            SELECT id FROM transactions
            WHERE merchant_id = ? AND UPPER(discount_code) = ? AND LOWER(email) != ?
              AND ((phone_hash != '' AND phone_hash = ?) OR (address_hash != '' AND address_hash = ?))
            LIMIT 1
            """,
            (merchant_id, discount_code, email, phone_hash, address_hash),
        )
        if cur.fetchone():
            score += 35
            reasons.append(f"Policy Abuse: First-order promo '{discount_code}' reused via shared phone/address")
            typologies.append("Policy / Promo Abuse")

    cur.execute("SELECT decline_threshold, review_threshold FROM merchants WHERE id = ?", (merchant_id,))
    m_row = cur.fetchone()
    decline_t = m_row["decline_threshold"] if m_row else 65
    review_t = m_row["review_threshold"] if m_row else 35
    conn.close()

    score = max(0, min(100, score))
    if score >= decline_t:
        decision = "DECLINE"
        warehouse_action = "HOLD / CANCEL ORDER"
    elif score >= review_t:
        decision = "REVIEW"
        warehouse_action = "SEND WHATSAPP OTP"
    else:
        decision = "APPROVE"
        warehouse_action = "SHIP IMMEDIATELY"

    fraud_type = typologies[0] if typologies else "Clean"

    return {
        "risk_score": score,
        "decision": decision,
        "warehouse_action": warehouse_action,
        "fraud_type": fraud_type,
        "reasons": reasons,
        "phone_hash": phone_hash,
        "address_hash": address_hash,
    }
# --- Synthetic / Placeholder Identity & Address Signals ---
    email_clean = (payload.get("email") or "").strip().lower()
    phone_raw = (payload.get("phone_number") or "").strip()
    phone_digits = "".join(ch for ch in phone_raw if ch.isdigit())
    ship_clean = (payload.get("shipping_address") or "").strip().lower()

    # 1. RFC 2606 reserved test domains & placeholder emails (e.g. jon@example.com)
    if email_clean.endswith(("@example.com", "@example.org", "@example.net", "@test.com", "@test.org")):
        score += 30
        reasons.append(f"Placeholder / RFC test email domain ({email_clean.split('@')[-1]})")
        if fraud_type == "Clean":
            fraud_type = "Synthetic Identity"

    # 2. Alphanumeric vanity numbers (555-555-SHIP) or fictional 555 / 000 exchanges
    if any(ch.isalpha() for ch in phone_raw) or phone_digits.startswith(("555", "1555", "000")):
        score += 30
        reasons.append(f"Invalid or fictional vanity phone number ({phone_raw})")
        if fraud_type == "Clean":
            fraud_type = "Synthetic Identity"

    # 3. Dummy / placeholder street or city strings (e.g. 123 Shipping Street, Shippington)
    if any(tok in ship_clean for tok in ("123 shipping", "shippington", "123 fake", "test street")):
        score += 25
        reasons.append("Placeholder / synthetic shipping address detected")
        if fraud_type == "Clean":
            fraud_type = "Synthetic Identity"