const DUMMY_TOKENS = ['test', 'fake', 'dummy', 'asdf', 'qwerty', 'admin', 'user', 'john doe', 'jane doe', 'abcd', 'none', 'null', 'na', 'unknown', 'nowhere', 'xyz'];
const DISPOSABLE_DOMAINS = new Set(['tempmail.com', 'mailinator.com', 'guerrillamail.com', 'yopmail.com', '10minutemail.com', 'trashmail.com', 'fakeinbox.com']);
const TRUSTED_PROVIDERS = ['gmail.com', 'outlook.com', 'yahoo.com', 'yahoo.co.in', 'hotmail.com', 'icloud.com', 'proton.me', 'protonmail.com', 'live.com', 'rediffmail.com'];
const FREIGHT_FORWARDERS = ['doral', 'po box', 'p.o. box', 'freight', 'logistics', 'forwarding', 'warehouse', 'drop box'];

const BIN_REGISTRY = {
  '411111': { country: 'USA', type: 'Test / Virtual Card' },
  '555555': { country: 'USA', type: 'Test / Virtual Card' },
  '453201': { country: 'USA', type: 'Credit' },
  '400012': { country: 'UK', type: 'Prepaid' },
  '431940': { country: 'India', type: 'Debit' },
  '524189': { country: 'India', type: 'Credit' },
  '652150': { country: 'India', type: 'RuPay Debit' }
};

const API_BASE = window.location.protocol.startsWith('http') ? '' : 'http://127.0.0.1:8000';
const DEMO_API_KEY = 'fs_live_demo_key_2026';
const DEMO_STORE_NAME = 'Default D2C Workspace';
const DEMO_WEBHOOK_SECRET = 'whsec_demo_secret_2026';

let MERCHANT_API_KEY = localStorage.getItem('fs_merchant_api_key') || DEMO_API_KEY;
let ACTIVE_STORE_NAME = localStorage.getItem('fs_merchant_store_name') || DEMO_STORE_NAME;
let ACTIVE_WEBHOOK_SECRET = localStorage.getItem('fs_merchant_webhook_secret') || DEMO_WEBHOOK_SECRET;

let history = JSON.parse(localStorage.getItem('fraud_history') || '[]');
let settings = JSON.parse(localStorage.getItem('fraud_settings') || '{"decline":65,"review":35,"whitelist":""}');
let lastBatchResults = [];
let currentFilter = 'ALL';
let isViewingArchivedLogs = false;

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function getClassificationLabel(tx) {
  const raw = tx.fraud_type || tx.fraud_classification || tx.classification;
  if (raw && raw !== 'undefined' && raw !== 'None') return raw;
  return tx.decision === 'APPROVE' ? 'Legitimate' : 'Risk / Velocity Signal';
}

function getUniqueHistory() {
  const seen = new Set();
  const unique = [];
  for (const t of history) {
    const id = String(t.transaction_id || '').trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    unique.push(t);
  }
  return unique;
}

function showTopToast(message, isError = false) {
  let toast = document.getElementById('fs-toast');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'fs-toast';
    document.body.appendChild(toast);
  }
  toast.className = isError
    ? 'fixed top-5 right-5 z-50 bg-red-500 text-white font-bold text-xs px-4 py-3 rounded-xl shadow-2xl transition-opacity duration-500'
    : 'fixed top-5 right-5 z-50 bg-emerald-500 text-slate-950 font-bold text-xs px-4 py-3 rounded-xl shadow-2xl transition-opacity duration-500';
  toast.innerText = message;
  toast.style.opacity = '1';
  setTimeout(() => { toast.style.opacity = '0'; }, 4000);
}

function copyTextValue(inputId) {
  const el = document.getElementById(inputId);
  if (!el) return;
  navigator.clipboard.writeText(el.value).then(() => {
    showTopToast('Copied to clipboard!');
  });
}

// ==========================================
// WORKSPACE DROPDOWN, LOGIN, SIGNUP & LOGOUT
// ==========================================
function toggleWorkspaceMenu(e) {
  if (e) e.stopPropagation();
  const menu = document.getElementById('workspace-dropdown-menu');
  if (!menu) return;
  refreshMerchantBadge();
  menu.classList.toggle('hidden');
}

function closeWorkspaceMenu() {
  document.getElementById('workspace-dropdown-menu')?.classList.add('hidden');
}

document.addEventListener('click', (e) => {
  const wrapper = document.getElementById('workspace-dropdown-wrapper');
  if (wrapper && !wrapper.contains(e.target)) {
    closeWorkspaceMenu();
  }
});

function refreshMerchantBadge() {
  const badge = document.getElementById('active-store-badge');
  if (badge) {
    badge.innerHTML = `<span>🏪 ${escapeHtml(ACTIVE_STORE_NAME)} • API Key</span><span class="text-[10px]">▾</span>`;
  }
  const ddTitle = document.getElementById('dropdown-store-title');
  const ddKey = document.getElementById('dropdown-api-preview');
  const nameEl = document.getElementById('modal-store-name');
  const keyEl = document.getElementById('modal-api-key');
  const secEl = document.getElementById('modal-webhook-secret');
  const urlEl = document.getElementById('modal-webhook-url');
  const logoutBtn = document.getElementById('modal-logout-btn');
  const ddLogoutBtn = document.getElementById('dropdown-logout-btn');

  if (ddTitle) ddTitle.innerText = ACTIVE_STORE_NAME;
  if (ddKey) ddKey.innerText = MERCHANT_API_KEY;
  if (nameEl) nameEl.innerText = ACTIVE_STORE_NAME;
  if (keyEl) keyEl.value = MERCHANT_API_KEY;
  if (secEl) secEl.value = ACTIVE_WEBHOOK_SECRET;
  if (urlEl) {
    const origin = window.location.protocol.startsWith('http') ? window.location.origin : 'http://127.0.0.1:8000';
    urlEl.value = `${origin}/api/webhook/shopify?api_key=${MERCHANT_API_KEY}`;
  }

  const isDemo = MERCHANT_API_KEY === DEMO_API_KEY;
  if (logoutBtn) logoutBtn.classList.toggle('hidden', isDemo);
  if (ddLogoutBtn) ddLogoutBtn.classList.toggle('hidden', isDemo);
}

function applyMerchantSession(data) {
  MERCHANT_API_KEY = data.api_key;
  ACTIVE_STORE_NAME = data.store_name;
  ACTIVE_WEBHOOK_SECRET = data.webhook_secret;
  localStorage.setItem('fs_merchant_api_key', MERCHANT_API_KEY);
  localStorage.setItem('fs_merchant_store_name', ACTIVE_STORE_NAME);
  localStorage.setItem('fs_merchant_webhook_secret', ACTIVE_WEBHOOK_SECRET);
  localStorage.setItem('fraudshield_merchant', JSON.stringify(data));
  refreshMerchantBadge();
  history = [];
  isViewingArchivedLogs = false;
  localStorage.removeItem('fraud_history');
  renderHistory();
  renderAnalytics();
  syncHistoryFromBackend();
}

function logoutMerchantWorkspace() {
  MERCHANT_API_KEY = DEMO_API_KEY;
  ACTIVE_STORE_NAME = DEMO_STORE_NAME;
  ACTIVE_WEBHOOK_SECRET = DEMO_WEBHOOK_SECRET;
  localStorage.removeItem('fs_merchant_api_key');
  localStorage.removeItem('fs_merchant_store_name');
  localStorage.removeItem('fs_merchant_webhook_secret');
  localStorage.removeItem('fraudshield_merchant');
  localStorage.removeItem('fraud_history');
  history = [];
  isViewingArchivedLogs = false;
  refreshMerchantBadge();
  renderHistory();
  renderAnalytics();
  syncHistoryFromBackend();
  closeAuthModal();
  showTopToast('Logged out — switched back to Default D2C Workspace.');
}

function openAuthModal(defaultTab = 'signup') {
  refreshMerchantBadge();
  document.getElementById('auth-feedback')?.classList.add('hidden');
  if (defaultTab === 'login') switchAuthTab('login');
  else switchAuthTab('signup');
  document.getElementById('auth-modal')?.classList.remove('hidden');
}

function closeAuthModal() {
  document.getElementById('auth-modal')?.classList.add('hidden');
}

function switchAuthTab(mode) {
  const isSignup = mode === 'signup';
  document.getElementById('merchant-signup-form')?.classList.toggle('hidden', !isSignup);
  document.getElementById('merchant-login-form')?.classList.toggle('hidden', isSignup);
  const signupBtn = document.getElementById('auth-tab-signup');
  const loginBtn = document.getElementById('auth-tab-login');
  if (signupBtn) {
    signupBtn.className = isSignup
      ? 'w-1/2 py-2 rounded-lg font-bold bg-cyan-500 text-slate-950 cursor-pointer'
      : 'w-1/2 py-2 rounded-lg font-medium text-slate-400 hover:text-white cursor-pointer';
  }
  if (loginBtn) {
    loginBtn.className = !isSignup
      ? 'w-1/2 py-2 rounded-lg font-bold bg-emerald-500 text-slate-950 cursor-pointer'
      : 'w-1/2 py-2 rounded-lg font-medium text-slate-400 hover:text-white cursor-pointer';
  }
}

function showAuthFeedback(msg, isError = false) {
  const box = document.getElementById('auth-feedback');
  if (!box) return;
  box.className = isError
    ? 'text-xs p-3 rounded-xl bg-red-500/15 border border-red-500/30 text-red-300'
    : 'text-xs p-3 rounded-xl bg-emerald-500/15 border border-emerald-500/30 text-emerald-300';
  box.innerText = msg;
  box.classList.remove('hidden');
}

async function handleMerchantSignup(e) {
  e.preventDefault();
  try {
    const res = await fetch(`${API_BASE}/api/merchants/signup`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        store_name: document.getElementById('signup-store-name').value.trim(),
        email: document.getElementById('signup-email').value.trim(),
        password: document.getElementById('signup-password').value
      })
    });
    const data = await res.json();
    if (!res.ok) return showAuthFeedback(data.detail || 'Signup failed', true);
    applyMerchantSession(data);
    e.target.reset();
    closeAuthModal();
    showTopToast(`✓ Welcome to FraudShield AI! Workspace "${data.store_name}" is now active.`);
  } catch (err) {
    showAuthFeedback('Server unreachable. Ensure FastAPI is running on port 8000.', true);
  }
}

async function handleMerchantLogin(e) {
  e.preventDefault();
  try {
    const res = await fetch(`${API_BASE}/api/merchants/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email: document.getElementById('login-email').value.trim(),
        password: document.getElementById('login-password').value
      })
    });
    const data = await res.json();
    if (!res.ok) return showAuthFeedback(data.detail || 'Login failed', true);
    applyMerchantSession(data);
    e.target.reset();
    closeAuthModal();
    showTopToast(`✓ Logged in to "${data.store_name}" workspace.`);
  } catch (err) {
    showAuthFeedback('Server unreachable. Ensure FastAPI is running on port 8000.', true);
  }
}

async function rotateMerchantApiKey() {
  if (!confirm('Regenerate API Key & Webhook Secret? You will need to update your Shopify webhook URL and secret afterwards.')) return;
  try {
    const res = await fetch(`${API_BASE}/api/merchants/rotate-key`, {
      method: 'POST',
      headers: { 'x-api-key': MERCHANT_API_KEY }
    });
    const data = await res.json();
    if (!res.ok) return showAuthFeedback(data.detail || 'Key rotation failed', true);
    applyMerchantSession(data);
    showAuthFeedback('New API key and webhook secret generated!');
    showTopToast('↻ API Key & Webhook Secret rotated.');
  } catch (err) {
    showAuthFeedback('Could not rotate keys. Check backend connection.', true);
  }
}

function toggleForgotPassword(show) {
  const panel = document.getElementById('forgotPasswordPanel');
  if (!panel) return;
  panel.classList.toggle('hidden', !show);
  if (show) {
    const loginEmail = document.getElementById('login-email')?.value || '';
    const resetEmail = document.getElementById('resetEmailInput');
    if (resetEmail && loginEmail) resetEmail.value = loginEmail;
  }
}

async function requestPasswordResetOtp() {
  const email = document.getElementById('resetEmailInput')?.value.trim();
  const btn = document.getElementById('sendOtpBtn');
  if (!email) {
    alert('Please enter your registered store email.');
    return;
  }
  btn.disabled = true;
  btn.textContent = 'Sending...';
  try {
    const res = await fetch(`${API_BASE}/api/merchants/forgot-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to send reset code.');
    document.getElementById('otpVerifyFields')?.classList.remove('hidden');
    btn.textContent = 'Resend Code';
    showTopToast('6-digit verification code sent to your email!');
  } catch (err) {
    btn.textContent = 'Send Code';
    alert(err.message);
  } finally {
    btn.disabled = false;
  }
}

async function submitPasswordReset() {
  const email = document.getElementById('resetEmailInput')?.value.trim();
  const otp = document.getElementById('resetOtpInput')?.value.trim();
  const new_password = document.getElementById('resetNewPasswordInput')?.value;
  if (!email || !otp || !new_password) {
    alert('Please enter your email, the 6-digit code, and a new password.');
    return;
  }
  try {
    const res = await fetch(`${API_BASE}/api/merchants/reset-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, otp, new_password })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Password reset failed.');
    applyMerchantSession(data.merchant);
    toggleForgotPassword(false);
    document.getElementById('otpVerifyFields')?.classList.add('hidden');
    closeAuthModal();
    showTopToast('Password updated! You are now logged in.');
  } catch (err) {
    alert(err.message);
  }
}

// ==========================================
// RISK ENGINE & LOCAL FALLBACK
// ==========================================
function stringSimilarity(s1, s2) {
  s1 = (s1 || '').toLowerCase().trim();
  s2 = (s2 || '').toLowerCase().trim();
  if (!s1 || !s2) return 0;
  if (s1 === s2) return 100;
  const m = Array.from({ length: s1.length + 1 }, () => Array(s2.length + 1).fill(0));
  for (let i = 0; i <= s1.length; i++) m[i][0] = i;
  for (let j = 0; j <= s2.length; j++) m[0][j] = j;
  for (let i = 1; i <= s1.length; i++) {
    for (let j = 1; j <= s2.length; j++) {
      const cost = s1[i - 1] === s2[j - 1] ? 0 : 1;
      m[i][j] = Math.min(m[i - 1][j] + 1, m[i][j - 1] + 1, m[i - 1][j - 1] + cost);
    }
  }
  return Math.round(((Math.max(s1.length, s2.length) - m[s1.length][s2.length]) / Math.max(s1.length, s2.length)) * 100);
}

function tokenOverlap(s1, s2) {
  const t1 = new Set((s1 || '').toLowerCase().replace(/[^a-z0-9\s]/g, '').split(/\s+/).filter(Boolean));
  const t2 = new Set((s2 || '').toLowerCase().replace(/[^a-z0-9\s]/g, '').split(/\s+/).filter(Boolean));
  if (!t1.size || !t2.size) return 0;
  let match = 0;
  t1.forEach(x => { if (t2.has(x)) match++; });
  return Math.round((match / Math.max(t1.size, t2.size)) * 100);
}

function checkDummy(text) {
  if (!text || text.trim().length < 3) return 'Missing or too short';
  const c = text.trim().toLowerCase();
  for (const tok of DUMMY_TOKENS) {
    if (new RegExp(`\\b${tok}\\b`, 'i').test(c)) return `Contains dummy word ("${tok}")`;
  }
  if (/(.)\1{3,}/.test(c)) return 'Contains 4+ repeated identical characters';
  if (/[bcdfghjklmnpqrstvwxyz]{5,}/.test(c.replace(/[^a-z]/g, ''))) return 'Contains gibberish consonant cluster';
  return null;
}

const VERHOEFF_D = [
  [0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],[4,0,1,2,3,9,5,6,7,8],
  [5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],[8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]
];
const VERHOEFF_P = [
  [0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],
  [9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]
];

function isValidVerhoeff(numStr) {
  let c = 0;
  const rev = numStr.split('').reverse();
  for (let i = 0; i < rev.length; i++) {
    c = VERHOEFF_D[c][VERHOEFF_P[i % 8][Number(rev[i])]];
  }
  return c === 0;
}

function validateIndianKYCId(idStr, fullName = '') {
  const clean = (idStr || '').replace(/\s+/g, '').toUpperCase();
  if (!clean) return null;

  if (/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(clean)) {
    const validHolderTypes = new Set(['P', 'C', 'H', 'F', 'A', 'T', 'B', 'L', 'J', 'G']);
    if (!validHolderTypes.has(clean[3])) {
      return { valid: false, reason: `PAN 4th character ('${clean[3]}') is not a valid taxpayer entity code` };
    }
    const parts = fullName.trim().toUpperCase().split(/\s+/).filter(Boolean);
    if (clean[3] === 'P' && parts.length >= 2 && clean[4] !== parts[parts.length - 1][0]) {
      return { valid: false, reason: `PAN 5th character ('${clean[4]}') does not match surname initial ('${parts[parts.length - 1][0]}')` };
    }
    return { valid: true, type: 'PAN' };
  }

  if (/^\d{12}$/.test(clean)) {
    if (['0', '1'].includes(clean[0]) || new Set(clean.split('')).size <= 2) {
      return { valid: false, reason: 'Aadhaar cannot start with 0/1 or consist of repeated digits' };
    }
    if (!isValidVerhoeff(clean)) {
      return { valid: false, reason: 'Aadhaar failed Verhoeff checksum (invalid/fabricated ID)' };
    }
    return { valid: true, type: 'Aadhaar' };
  }

  return { valid: false, reason: 'Invalid Indian KYC ID format (must be 10-char PAN like ABCDE1234F or 12-digit Aadhaar)' };
}

function analyzeTransaction(tx, currentHistory) {
  const fullName = (tx.full_name || '').trim();
  const email = (tx.email || '').trim().toLowerCase();
  const phone = (tx.phone_number || '').trim();
  const cardBin = String(tx.card_bin || '').trim();
  const cardLast4 = String(tx.card_last4 || '').trim();
  const ipCountry = (tx.ip_country || 'India').trim();
  const orderHour = tx.order_hour !== undefined ? Number(tx.order_hour) : 14;
  const kycId = (tx.kyc_id_number || '').trim();
  const billing = (tx.billing_address || '').trim();
  const shipping = (tx.shipping_address || '').trim();
  const amount = parseFloat(tx.amount) || 0;
  const docName = (tx.doc_name || '').trim();
  const docAddr = (tx.doc_address || '').trim();
  const docRaw = (tx.doc_raw_text || '').trim().toLowerCase();

  const whitelistItems = settings.whitelist.split(',').map(w => w.trim().toLowerCase()).filter(Boolean);
  const emailDomain = email.split('@')[1] || '';
  if (whitelistItems.includes(email) || whitelistItems.includes(emailDomain)) {
    return {
      transaction_id: tx.transaction_id || `TXN-${Math.floor(10000 + Math.random() * 90000)}`,
      full_name: fullName, email, phone_number: phone, card_bin: cardBin, card_last4: cardLast4,
      ip_country: ipCountry, billing_address: billing, shipping_address: shipping, amount,
      risk_score: 0, decision: 'APPROVE', fraud_type: 'Legitimate (VIP Whitelisted)',
      analyst_note: 'Auto-approved via VIP Whitelist',
      reasons: ['Matched trusted VIP email/domain whitelist'],
      timestamp: new Date().toISOString()
    };
  }

  let score = 0;
  const reasons = [];
  const signals = { synthetic: false, cardTesting: false, ato: false, docForgery: false, fraudRing: false };

  const digits = phone.replace(/\D/g, '');
  const local10 = digits.slice(-10);

  const nameDummy = checkDummy(fullName);
  if (nameDummy || fullName.split(/\s+/).length < 2) {
    score += 35; signals.synthetic = true;
    reasons.push(`Invalid cardholder name: ${nameDummy || 'Missing first and last name'}`);
  }

  let nameEmailSim = 0;
  if (!/^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$/.test(email)) {
    score += 45; signals.synthetic = true; reasons.push('Malformed email address');
  } else {
    const [handle, domain] = email.split('@');
    if (DISPOSABLE_DOMAINS.has(domain)) {
      score += 45; signals.synthetic = true; reasons.push(`Disposable email provider (${domain})`);
    } else if (!TRUSTED_PROVIDERS.includes(domain)) {
      let best = 0, closest = '';
      TRUSTED_PROVIDERS.forEach(p => {
        const sim = stringSimilarity(domain, p);
        if (sim > best) { best = sim; closest = p; }
      });
      if (best >= 72 && best < 100) {
        score += 45; signals.synthetic = true; reasons.push(`Typosquatted email domain "${domain}" (mimics "${closest}")`);
      } else {
        score += 35; signals.synthetic = true; reasons.push(`Unverified/non-standard email domain "${domain}"`);
      }
    }
    const hDummy = checkDummy(handle);
    if (hDummy) { score += 30; signals.synthetic = true; reasons.push(`Email handle flagged: ${hDummy}`); }
    const trailingDigits = handle.match(/(\d+)$/);
    if (trailingDigits) {
      const dStr = trailingDigits[1];
      const isBirthYear = dStr.length === 4 && Number(dStr) >= 1950 && Number(dStr) <= 2010;
      const isIndianMobileInEmail = dStr.length === 10 && ['6', '7', '8', '9'].includes(dStr[0]) && new Set(dStr.split('')).size > 2;
      const matchesPhone = local10 && dStr === local10;
      if (!isBirthYear && !isIndianMobileInEmail && !matchesPhone && (!TRUSTED_PROVIDERS.includes(domain) || dStr.length >= 5)) {
        score += 20;
        reasons.push('Suspicious trailing digit pattern in email handle');
      }
    }
    nameEmailSim = stringSimilarity(fullName.toLowerCase().replace(/[^a-z]/g, ''), handle.replace(/[^a-z]/g, ''));
    if (nameEmailSim < 45) { score += 15; reasons.push(`Low name-to-email similarity (${nameEmailSim}%)`); }
  }

  if (digits.length < 10) {
    score += 45; signals.synthetic = true; reasons.push('Phone number has fewer than 10 digits');
  } else if (new Set(local10.split('')).size <= 2 || /(\d)\1{4,}/.test(local10)) {
    score += 45; signals.synthetic = true; reasons.push('Phone number contains 5+ repeated fake digits');
  } else if (['1234567890', '0123456789', '9876543210'].includes(local10)) {
    score += 45; signals.synthetic = true; reasons.push('Phone number is sequential dummy pattern');
  } else if ((phone.startsWith('+91') || digits.length === 10) && !['6', '7', '8', '9'].includes(local10[0])) {
    score += 45; signals.synthetic = true; reasons.push(`Invalid Indian mobile prefix ("${local10[0]}") — must start with 6–9`);
  }

  if (!/^\d{4}$/.test(cardLast4) || ['0000', '1111', '1234', '9999'].includes(cardLast4)) {
    score += 35; signals.synthetic = true; reasons.push(`Invalid/dummy card last 4 ("${cardLast4}")`);
  }
  if (cardBin && /^\d{6}$/.test(cardBin)) {
    const binInfo = BIN_REGISTRY[cardBin];
    if (binInfo) {
      if (binInfo.type.includes('Test') || binInfo.type.includes('Prepaid')) {
        score += 25; signals.synthetic = true;
        reasons.push(`High-risk Card BIN ${cardBin} (${binInfo.type})`);
      }
      if (ipCountry && binInfo.country.toLowerCase() !== ipCountry.toLowerCase()) {
        score += 30; signals.ato = true;
        reasons.push(`BIN-to-IP mismatch: Card issued in ${binInfo.country}, order placed from IP in ${ipCountry}`);
      }
    }
  }

  const isIndiaBilling = /\b\d{6}\b/.test(billing) || billing.toLowerCase().includes('india');
  if (isIndiaBilling && ipCountry && !['india', 'in'].includes(ipCountry.toLowerCase())) {
    score += 35; signals.ato = true;
    reasons.push(`IP Geolocation anomaly: Indian billing address accessed from ${ipCountry} IP`);
  }
  if (orderHour >= 1 && orderHour <= 4 && amount >= 300) {
    score += 20; signals.ato = true;
    reasons.push(`Unusual late-night high-value order (${orderHour}:00 hrs for $${amount.toFixed(2)})`);
  }

  const bDummy = checkDummy(billing);
  const sDummy = checkDummy(shipping);
  if (bDummy) { score += 45; signals.synthetic = true; reasons.push(`Billing address: ${bDummy}`); }
  if (sDummy) { score += 45; signals.synthetic = true; reasons.push(`Shipping address: ${sDummy}`); }
  if (!/\b\d{5,6}\b/.test(billing)) { score += 20; reasons.push('Billing address missing 5/6-digit PIN/ZIP code'); }
  if (!/\b\d{5,6}\b/.test(shipping)) { score += 20; reasons.push('Shipping address missing 5/6-digit PIN/ZIP code'); }

  const isReshipper = FREIGHT_FORWARDERS.some(k => shipping.toLowerCase().includes(k));
  if (isReshipper) { score += 30; signals.ato = true; reasons.push('Shipping address matches freight forwarder / PO Box'); }

  const addrSim = tokenOverlap(billing, shipping);
  if (addrSim < 50) { score += 25; signals.ato = true; reasons.push(`Billing & shipping addresses mismatch (${addrSim}% overlap)`); }

  const sameUserHistory = currentHistory.filter(h => h.email === email || h.phone_number === phone);
  const pastCards = new Set(sameUserHistory.map(h => h.card_last4));
  if (cardLast4) pastCards.add(cardLast4);
  if (pastCards.size >= 3) {
    score += 50; signals.cardTesting = true;
    reasons.push(`Card testing velocity: ${pastCards.size} distinct cards used by same user`);
  }

  const hadSmallProbe = sameUserHistory.some(h => Number(h.amount) <= 25);
  if (hadSmallProbe && amount >= 300) {
    score += 35; signals.cardTesting = true;
    reasons.push(`Amount escalation pattern: Small probe transaction followed by $${amount.toFixed(2)} purchase`);
  }

  const linkedByShip = new Set(
    currentHistory.filter(h => (h.shipping_address || '').toLowerCase() === shipping.toLowerCase() && h.email !== email).map(h => h.email)
  );
  if (linkedByShip.size >= 2) {
    score += 45; signals.fraudRing = true;
    reasons.push(`Fraud Ring Link: ${linkedByShip.size + 1} distinct accounts share identical shipping address`);
  }

  const linkedByCard = new Set(
    currentHistory.filter(h => h.card_last4 === cardLast4 && h.email !== email).map(h => h.email)
  );
  if (linkedByCard.size >= 2) {
    score += 45; signals.fraudRing = true;
    reasons.push(`Fraud Ring Link: Card ending in ${cardLast4} used across ${linkedByCard.size + 1} unrelated accounts`);
  }

  const kycCheck = validateIndianKYCId(kycId);
  if (kycCheck && !kycCheck.valid) {
    score += 45; signals.docForgery = true;
    reasons.push(`KYC ID Validation Failed: ${kycCheck.reason}`);
  }

  let docNameMatch = null, docAddrMatch = null;
  if (docName) {
    docNameMatch = tokenOverlap(fullName, docName);
    if (docNameMatch < 75) { score += 45; signals.docForgery = true; reasons.push(`KYC Document name mismatch ("${docName}" vs "${fullName}", ${docNameMatch}%)`); }
  }
  if (docAddr) {
    docAddrMatch = tokenOverlap(billing, docAddr);
    if (docAddrMatch < 70) { score += 40; signals.docForgery = true; reasons.push(`KYC Document address mismatch (${docAddrMatch}%)`); }
  }
  if (!docName && docRaw) {
    const tokens = fullName.toLowerCase().split(/\s+/).filter(t => t.length > 2);
    if (!tokens.some(t => docRaw.includes(t))) {
      score += 45; signals.docForgery = true; reasons.push('Cardholder name not found in uploaded OCR document text');
    }
  }

  const riskScore = Math.min(100, score);
  const decision = riskScore >= settings.decline ? 'DECLINE' : riskScore >= settings.review ? 'REVIEW' : 'APPROVE';
  let classification = 'Legitimate';
  if (decision !== 'APPROVE') {
    if (signals.docForgery) classification = 'Document Forgery / KYC Fraud';
    else if (signals.fraudRing) classification = 'Organized Fraud Ring (Entity Link)';
    else if (signals.cardTesting) classification = 'Card Testing / Escalation';
    else if (signals.synthetic) classification = 'Synthetic Identity Fraud';
    else if (signals.ato) classification = isReshipper ? 'Triangulation / Reshipping Fraud' : 'Account Takeover (ATO)';
    else classification = 'Suspicious Identity Anomaly';
  }

  return {
    transaction_id: tx.transaction_id || `TXN-${Math.floor(10000 + Math.random() * 90000)}`,
    full_name: fullName, email, phone_number: phone, card_bin: cardBin, card_last4: cardLast4,
    ip_country: ipCountry, billing_address: billing, shipping_address: shipping, amount,
    risk_score: riskScore, decision, fraud_type: classification,
    analyst_note: '',
    reasons: reasons.length ? reasons : ['All identity, link, behavioral, and address checks passed'],
    timestamp: new Date().toISOString()
  };
}

// ==========================================
// INVESTIGATION MODAL & SHOPIFY DISPOSITION
// ==========================================
async function overrideTransactionDecision(transactionId, newDecision) {
  const noteEl = document.getElementById('modal-analyst-note');
  const analystNote = noteEl ? noteEl.value.trim() : '';

  try {
    const res = await fetch(`${API_BASE}/api/transactions/${encodeURIComponent(transactionId)}/decision`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': MERCHANT_API_KEY
      },
      body: JSON.stringify({ decision: newDecision, analyst_note: analystNote }),
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || 'Failed to update transaction decision.');
    }

    const data = await res.json();
    // Optimistically reflect updated decision and analyst note in local state immediately
    history = history.map(item =>
      item.transaction_id === transactionId
        ? {
            ...item,
            decision: data.decision || newDecision,
            warehouse_action: data.warehouse_action || item.warehouse_action,
            analyst_note: data.analyst_note || analystNote,
            shopify_sync_status:
              data.shopify_sync && data.shopify_sync.status === 'ok'
                ? data.shopify_sync.actions.join(', ')
                : item.shopify_sync_status
          }
        : item
    );
    localStorage.setItem('fraud_history', JSON.stringify(history));
    renderHistory();
    renderAnalytics();

    await syncHistoryFromBackend(false);
    closeTxModal();

    if (data.shopify_sync && data.shopify_sync.status === 'ok') {
      showTopToast(`✓ ${transactionId} → ${newDecision} | Shopify: ${data.shopify_sync.actions.join(', ')}`);
    } else {
      showTopToast(`✓ Order ${transactionId} updated to ${newDecision}.`);
    }
  } catch (err) {
    history = history.map(item => {
      if (item.transaction_id === transactionId) {
        return {
          ...item,
          decision: newDecision,
          fraud_type: newDecision === 'APPROVE' ? 'Legitimate (Analyst Approved)' : getClassificationLabel(item),
          analyst_note: analystNote || `Manually marked ${newDecision} by analyst`
        };
      }
      return item;
    });
    localStorage.setItem('fraud_history', JSON.stringify(history));
    renderHistory();
    renderAnalytics();
    closeTxModal();
    showTopToast(`Updated ${transactionId} locally (${err.message}).`, true);
  }
}

function openTxModal(txId) {
  const tx = history.find(item => item.transaction_id === txId) || lastBatchResults.find(item => item.transaction_id === txId);
  if (!tx) return;

  window.activeCaseTransactionId = tx.transaction_id;

  const badgeClass = tx.decision === 'DECLINE' ? 'border-red-500/40 bg-red-500/15 text-red-400'
    : tx.decision === 'REVIEW' ? 'border-amber-500/40 bg-amber-500/15 text-amber-400'
    : 'border-emerald-500/40 bg-emerald-500/15 text-emerald-400';
  const scoreColor = tx.decision === 'DECLINE' ? 'text-red-400' : tx.decision === 'REVIEW' ? 'text-amber-400' : 'text-emerald-400';
  const classification = getClassificationLabel(tx);
  const reasonsList = Array.isArray(tx.reasons) && tx.reasons.length ? tx.reasons : ['All identity, geolocation, and behavioral checks passed'];

  const targetAddress = (tx.shipping_address || tx.billing_address || '').trim();
  const encodedAddress = encodeURIComponent(targetAddress);
  const hasAddress = Boolean(targetAddress && targetAddress !== '—');
  const mapEmbedUrl = `https://maps.google.com/maps?q=${encodedAddress}&t=&z=14&ie=UTF8&iwloc=&output=embed`;
  const mapExternalUrl = `https://www.google.com/maps/search/?api=1&query=${encodedAddress}`;

  const shopifySyncBadge = tx.shopify_sync_status
    ? `<div class="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-lg px-3 py-2">
         <strong>Shopify Sync:</strong> ${escapeHtml(tx.shopify_sync_status)}
       </div>`
    : '';

  document.getElementById('modal-tx-id').innerText = `${tx.transaction_id} • Case Investigation & Disposition`;
  document.getElementById('modal-tx-title').innerText = `${tx.full_name} — ${classification}`;

  document.getElementById('modal-body').innerHTML = `
    <div class="flex items-center justify-between bg-slate-950 p-4 rounded-xl border border-slate-800">
      <div>
        <div class="text-xs text-slate-400">Risk Score</div>
        <div class="text-4xl font-black ${scoreColor}">${tx.risk_score} <span class="text-xs font-normal text-slate-500">/ 100</span></div>
      </div>
      <div class="text-right">
        <span class="px-3.5 py-1.5 rounded-xl border ${badgeClass} text-xs font-bold">${tx.decision}</span>
        <div class="text-xs text-slate-400 mt-2">Amount: <strong class="text-white">$${Number(tx.amount || 0).toFixed(2)}</strong></div>
      </div>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 bg-slate-950 p-4 rounded-xl border border-slate-800 text-xs">
      <div><span class="text-slate-400 block">Full Name</span><strong class="text-white">${escapeHtml(tx.full_name)}</strong></div>
      <div><span class="text-slate-400 block">Email Address</span><strong class="text-white">${escapeHtml(tx.email || '—')}</strong></div>
      <div><span class="text-slate-400 block">Phone Number</span><strong class="text-white">${escapeHtml(tx.phone_number || '—')}</strong></div>
      <div><span class="text-slate-400 block">Card BIN / Last 4</span><strong class="text-white font-mono">${escapeHtml(tx.card_bin || 'N/A')} •••• ${escapeHtml(tx.card_last4 || 'N/A')}</strong></div>
      <div><span class="text-slate-400 block">IP Country</span><strong class="text-white">${escapeHtml(tx.ip_country || 'Unknown')}</strong></div>
      <div><span class="text-slate-400 block">Analyst Status &amp; Note</span><strong class="text-cyan-400">${escapeHtml(tx.analyst_note || 'Automated Decision')}</strong></div>
      <div class="sm:col-span-2"><span class="text-slate-400 block">Billing Address</span><strong class="text-white">${escapeHtml(tx.billing_address || '—')}</strong></div>
      <div class="sm:col-span-2"><span class="text-slate-400 block">Shipping Address</span><strong class="text-white">${escapeHtml(tx.shipping_address || '—')}</strong></div>
    </div>

    <!-- Google Maps Location Verification -->
    <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-xs uppercase text-slate-400 font-semibold">📍 Delivery Location Verification (Google Maps)</h4>
        ${hasAddress ? `
          <a href="${mapExternalUrl}" target="_blank" rel="noopener noreferrer" class="text-xs px-2.5 py-1 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/40 text-cyan-300 font-semibold transition">
            Open in Google Maps ↗
          </a>
        ` : ''}
      </div>
      ${hasAddress ? `
        <div class="w-full h-56 rounded-xl overflow-hidden border border-slate-800 bg-slate-900">
          <iframe
            title="Delivery Location Map"
            src="${mapEmbedUrl}"
            class="w-full h-full border-0"
            loading="lazy"
            referrerpolicy="no-referrer-when-downgrade">
          </iframe>
        </div>
        <p class="text-[11px] text-slate-400">Showing pin for: <span class="text-slate-200">${escapeHtml(targetAddress)}</span></p>
      ` : `
        <p class="text-xs text-slate-500">No shipping or billing address available for this order.</p>
      `}
    </div>

    <div>
      <h4 class="text-xs uppercase text-slate-400 font-semibold mb-2">Triggered Risk Signals (${reasonsList.length})</h4>
      <ul class="space-y-2">${reasonsList.map(r => `<li class="text-xs bg-slate-950 border border-slate-800 px-3.5 py-2.5 rounded-lg text-slate-200">• ${escapeHtml(r)}</li>`).join('')}</ul>
    </div>

    <!-- Two-Way Analyst Disposition & Shopify Hold Control -->
    <div class="bg-slate-950 border border-slate-800 rounded-xl p-4 space-y-3">
      <div class="flex items-center justify-between">
        <span class="text-xs font-semibold text-slate-300 uppercase tracking-wider">Analyst Disposition &amp; Shopify Hold Control</span>
        <span class="text-[11px] text-slate-400">Two-Way Admin Sync</span>
      </div>
      ${shopifySyncBadge}
      <input id="modal-analyst-note" type="text"
        value="${escapeHtml(tx.analyst_note || '')}"
        placeholder="Add verification note (e.g. Verified customer via callback)..."
        class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white" />
      <div class="flex flex-wrap gap-2">
        <button type="button" onclick="overrideTransactionDecision('${escapeHtml(tx.transaction_id)}', 'APPROVE')"
          class="px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold cursor-pointer">
          ✓ Approve &amp; Release Shopify Hold
        </button>
        <button type="button" onclick="overrideTransactionDecision('${escapeHtml(tx.transaction_id)}', 'REVIEW')"
          class="px-3.5 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold cursor-pointer">
          ⏸ Hold for Review
        </button>
        <button type="button" onclick="overrideTransactionDecision('${escapeHtml(tx.transaction_id)}', 'DECLINE')"
          class="px-3.5 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold cursor-pointer">
          ✕ Confirm Decline &amp; Hold
        </button>
      </div>
    </div>
  `;

  document.getElementById('tx-modal').classList.remove('hidden');
}

function closeTxModal() {
  document.getElementById('tx-modal').classList.add('hidden');
}

function copyCurrentModalDisputeReport() {
  const idText = (document.getElementById('modal-tx-id')?.innerText || '').trim();
  const tx = history.find(h => idText.includes(h.transaction_id)) || history[0];
  if (!tx) return;

  const narrative = [
    `=== FRAUDSHIELD AI — DISPUTE & SAR INVESTIGATION EVIDENCE PACK ===`,
    `Transaction ID : ${tx.transaction_id}`,
    `Timestamp      : ${tx.timestamp || new Date().toISOString()}`,
    `Customer Name  : ${tx.full_name}`,
    `Email / Phone  : ${tx.email} | ${tx.phone_number}`,
    `Amount         : $${Number(tx.amount || 0).toFixed(2)}`,
    `Card BIN/Last4 : ${tx.card_bin || 'N/A'}******${tx.card_last4 || 'N/A'} (IP Country: ${tx.ip_country})`,
    `Shipping Addr  : ${tx.shipping_address}`,
    `Risk Verdict   : ${tx.decision} (Score: ${tx.risk_score}/100 — ${getClassificationLabel(tx)})`,
    `Analyst Note   : ${tx.analyst_note || 'None'}`,
    `Evidence Signals:`,
    ...(tx.reasons && tx.reasons.length ? tx.reasons.map(r => `  - ${r}`) : ['  - All identity, geolocation, and behavioral checks passed'])
  ].join('\n');

  navigator.clipboard.writeText(narrative).then(() => {
    showTopToast(`Dispute / SAR Evidence Pack for ${tx.transaction_id} copied!`);
  });
}

// ==========================================
// SIMULATOR & BACKEND SYNC
// ==========================================
async function handleDocOCR(e) {
  const file = e.target.files[0];
  if (!file) return;
  const statusEl = document.getElementById('ocr-status');
  const rawBox = document.getElementById('doc_raw_text');
  statusEl.classList.remove('hidden');
  statusEl.innerText = 'Scanning document with Tesseract OCR...';
  try {
    const worker = await Tesseract.createWorker('eng');
    const ret = await worker.recognize(file);
    await worker.terminate();
    rawBox.classList.remove('hidden');
    rawBox.value = ret.data.text.trim();
    statusEl.innerText = 'OCR scan complete. Click Analyze Transaction Risk.';
  } catch (err) {
    statusEl.innerText = 'OCR unavailable offline; enter Document Name/Address manually.';
  }
}

async function handleFormSubmit(e) {
  e.preventDefault();
  const payload = {
    transaction_id: document.getElementById('transaction_id').value.trim(),
    amount: parseFloat(document.getElementById('amount').value) || 0,
    order_hour: parseInt(document.getElementById('order_hour').value, 10) || 14,
    payment_method: document.getElementById('payment_method')?.value || 'Prepaid',
    discount_code: document.getElementById('discount_code')?.value.trim() || '',
    quantity: parseInt(document.getElementById('quantity')?.value || '1', 10) || 1,
    full_name: document.getElementById('full_name').value.trim(),
    email: document.getElementById('email').value.trim(),
    phone_number: document.getElementById('phone_number').value.trim(),
    card_bin: document.getElementById('card_bin').value.trim(),
    card_last4: document.getElementById('card_last4').value.trim(),
    ip_country: document.getElementById('ip_country').value.trim(),
    billing_address: document.getElementById('billing_address').value.trim(),
    shipping_address: document.getElementById('shipping_address').value.trim()
  };

  try {
    const res = await fetch(`${API_BASE}/api/analyze`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': MERCHANT_API_KEY
      },
      body: JSON.stringify(payload)
    });
    if (!res.ok) throw new Error('API analyze failed');
    const result = await res.json();
    isViewingArchivedLogs = false;
    history.unshift(result);
    localStorage.setItem('fraud_history', JSON.stringify(history));
    renderResult(result);
    renderHistory();
    renderAnalytics();
  } catch (err) {
    const fallbackResult = analyzeTransaction({
      ...payload,
      kyc_id_number: document.getElementById('kyc_id_number')?.value || '',
      doc_name: document.getElementById('doc_name')?.value || '',
      doc_address: document.getElementById('doc_address')?.value || '',
      doc_raw_text: document.getElementById('doc_raw_text')?.value || ''
    }, history);
    history.unshift(fallbackResult);
    localStorage.setItem('fraud_history', JSON.stringify(history));
    renderResult(fallbackResult);
    renderHistory();
    renderAnalytics();
  }
  document.getElementById('transaction_id').value = `TXN-${Math.floor(10000 + Math.random() * 90000)}`;
}

function renderResult(res) {
  const badgeClass = res.decision === 'DECLINE' ? 'border-red-500/40 bg-red-500/15 text-red-400'
    : res.decision === 'REVIEW' ? 'border-amber-500/40 bg-amber-500/15 text-amber-400'
    : 'border-emerald-500/40 bg-emerald-500/15 text-emerald-400';
  const scoreColor = res.decision === 'DECLINE' ? 'text-red-400' : res.decision === 'REVIEW' ? 'text-amber-400' : 'text-emerald-400';

  const panel = document.getElementById('result-panel');
  panel.className = 'lg:col-span-6 bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-5 text-left';
  panel.innerHTML = `
    <div class="flex items-center justify-between border-b border-slate-800 pb-4">
      <div>
        <span class="text-xs text-slate-400">${escapeHtml(res.transaction_id)} • Risk Score</span>
        <div class="text-5xl font-black ${scoreColor} mt-1">${res.risk_score} <span class="text-sm font-normal text-slate-500">/ 100</span></div>
      </div>
      <span class="px-4 py-2 rounded-xl border ${badgeClass} text-sm font-bold">${escapeHtml(res.decision)}</span>
    </div>
    <div class="p-4 rounded-xl border ${badgeClass}">
      <div class="text-xs uppercase opacity-80">Detected Classification</div>
      <div class="text-xl font-bold text-white mt-0.5">${escapeHtml(getClassificationLabel(res))}</div>
    </div>
    <div>
      <h3 class="text-xs uppercase text-slate-400 font-semibold mb-2">Triggered Signals &amp; Reasons</h3>
      <ul class="space-y-2">${(res.reasons || []).map(r => `<li class="text-sm bg-slate-950 border border-slate-800 px-3.5 py-2.5 rounded-lg text-slate-200">• ${escapeHtml(r)}</li>`).join('')}</ul>
    </div>`;
}

function applyPreset(type) {
  document.getElementById('doc_name').value = '';
  document.getElementById('doc_address').value = '';
  document.getElementById('kyc_id_number').value = '';
  if (type === 'legit') {
    document.getElementById('full_name').value = 'Priya Sharma';
    document.getElementById('email').value = 'priya.sharma@gmail.com';
    document.getElementById('phone_number').value = '+919876543210';
    document.getElementById('card_bin').value = '524189';
    document.getElementById('card_last4').value = '7492';
    document.getElementById('ip_country').value = 'India';
    document.getElementById('order_hour').value = '15';
    document.getElementById('billing_address').value = '18 Connaught Place, New Delhi 110001';
    document.getElementById('shipping_address').value = '18 Connaught Place, New Delhi 110001';
    document.getElementById('amount').value = '149.00';
  } else if (type === 'fraud_ring') {
    const names = ['Karan Malhotra', 'Neha Kapoor', 'Amitabh Joshi'];
    const pick = names[Math.floor(Math.random() * names.length)];
    document.getElementById('full_name').value = pick;
    document.getElementById('email').value = `${pick.toLowerCase().replace(' ', '.')}${Math.floor(10 + Math.random() * 89)}@gmail.com`;
    document.getElementById('phone_number').value = `+9198${Math.floor(10000000 + Math.random() * 89999999)}`;
    document.getElementById('card_bin').value = '524189';
    document.getElementById('card_last4').value = '8844';
    document.getElementById('ip_country').value = 'India';
    document.getElementById('billing_address').value = '99 Drop Hub Warehouse, Sector 62, Noida 201301';
    document.getElementById('shipping_address').value = '99 Drop Hub Warehouse, Sector 62, Noida 201301';
    document.getElementById('amount').value = '320.00';
  } else if (type === 'ato') {
    document.getElementById('full_name').value = 'Rohan Verma';
    document.getElementById('email').value = 'rohan.verma@yahoo.com';
    document.getElementById('phone_number').value = '+919811223344';
    document.getElementById('card_bin').value = '453201';
    document.getElementById('card_last4').value = '6190';
    document.getElementById('ip_country').value = 'Nigeria';
    document.getElementById('order_hour').value = '3';
    document.getElementById('billing_address').value = '24 Park Street, Kolkata 700016';
    document.getElementById('shipping_address').value = '88 Express Cargo Lane, Mumbai 400099';
    document.getElementById('amount').value = '780.00';
  } else if (type === 'doc_forgery') {
    document.getElementById('full_name').value = 'Vikram Singh';
    document.getElementById('email').value = 'vikram.singh@outlook.com';
    document.getElementById('phone_number').value = '+919988776655';
    document.getElementById('kyc_id_number').value = 'ABCZ12345X';
    document.getElementById('doc_name').value = 'Suresh Kumar';
    document.getElementById('doc_address').value = '77 Civil Lines, Jaipur 302006';
    document.getElementById('amount').value = '1250.00';
  }
}

// ==========================================
// BULK EXCEL / CSV AUDITOR & EXPORT
// ==========================================
function downloadTemplate() {
  const rows = [
    ['transaction_id', 'full_name', 'email', 'phone_number', 'card_bin', 'card_last4', 'ip_country', 'billing_address', 'shipping_address', 'amount'],
    ['TXN-1001', 'Ananya Iyer', 'ananya.iyer@gmail.com', '+919820112233', '524189', '5512', 'India', '12 Indiranagar, Bengaluru 560038', '12 Indiranagar, Bengaluru 560038', 210],
    ['TXN-1002', 'Arjun Mehta', 'arjun.mehta94@outook.com', '+912222223344', '411111', '4821', 'USA', '42 MG Road, Gurugram 122001', '42 MG Road, Gurugram 122001', 499],
    ['TXN-1003', 'Ring Member 1', 'ring1@gmail.com', '+919811112221', '524189', '9001', 'India', '10 MG Road, Pune 411001', '77 Shared Drop Point, Delhi 110001', 250],
    ['TXN-1004', 'Ring Member 2', 'ring2@yahoo.com', '+919811112222', '524189', '9002', 'India', '22 Park Ave, Mumbai 400001', '77 Shared Drop Point, Delhi 110001', 260],
    ['TXN-1005', 'Ring Member 3', 'ring3@outlook.com', '+919811112223', '524189', '9003', 'India', '33 Salt Lake, Kolkata 700064', '77 Shared Drop Point, Delhi 110001', 270]
  ];
  const ws = XLSX.utils.aoa_to_sheet(rows);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, 'Orders');
  XLSX.writeFile(wb, 'fraud_audit_template.xlsx');
}

function normalizeSpreadsheetRow(row, index) {
  const pick = (...keys) => {
    for (const k of keys) {
      const match = Object.keys(row).find((col) => col.trim().toLowerCase() === k.toLowerCase());
      if (match && row[match] !== undefined && row[match] !== null && String(row[match]).trim() !== '') {
        return String(row[match]).trim();
      }
    }
    return '';
  };

  const rawAmount = pick('amount', 'total', 'total_price', 'order_amount', 'subtotal', 'price').replace(/[^0-9.-]/g, '');
  const gateway = pick('payment_method', 'payment method', 'gateway', 'payment').toLowerCase();

  return {
    transaction_id: pick('transaction_id', 'order_id', 'order id', 'name', 'id') || `BULK-${Date.now()}-${index + 1}`,
    full_name: pick('full_name', 'customer_name', 'customer name', 'billing name', 'shipping name', 'name') || 'Unknown Customer',
    email: pick('email', 'customer_email', 'customer email') || '',
    phone_number: pick('phone_number', 'phone', 'shipping phone', 'billing phone') || '',
    card_bin: pick('card_bin', 'bin').replace(/\D/g, '').slice(0, 6),
    card_last4: pick('card_last4', 'last4').replace(/\D/g, '').slice(-4),
    ip_country: pick('ip_country', 'country', 'shipping country', 'billing country') || 'India',
    billing_address: pick('billing_address', 'billing address', 'billing street', 'address') || '',
    shipping_address: pick('shipping_address', 'shipping address', 'shipping street', 'address') || '',
    amount: parseFloat(rawAmount) || 0,
    payment_method: gateway.includes('cod') || gateway.includes('cash') ? 'COD' : 'Prepaid',
    discount_code: pick('discount_code', 'discount code', 'coupon', 'promo_code'),
    quantity: parseInt(pick('quantity', 'qty', 'lineitem quantity') || '1', 10) || 1,
    order_hour: parseInt(pick('order_hour', 'hour') || '14', 10) || 14
  };
}

async function handleBulkSpreadsheetUpload(file) {
  if (!file) return;
  try {
    const buffer = await file.arrayBuffer();
    const workbook = XLSX.read(buffer, { type: 'array' });
    const firstSheet = workbook.Sheets[workbook.SheetNames[0]];
    const rawRows = XLSX.utils.sheet_to_json(firstSheet, { raw: false, defval: '' });

    if (!rawRows.length) {
      alert('The uploaded spreadsheet has no data rows.');
      return;
    }

    const orders = rawRows.map((row, idx) => normalizeSpreadsheetRow(row, idx));
    const res = await fetch(`${API_BASE}/api/analyze/bulk`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': MERCHANT_API_KEY
      },
      body: JSON.stringify({ orders })
    });

    const rawText = await res.text();
    const parsedData = rawText ? JSON.parse(rawText) : {};
    if (!res.ok) throw new Error(parsedData.detail || `Bulk upload failed (${res.status})`);

    const txList = parsedData.transactions || [];
    lastBatchResults = txList;
    window.lastBulkAuditedTransactions = txList;

    const resultsArea = document.getElementById('bulk-results-area');
    const statsEl = document.getElementById('bulk-stats');
    const tbody = document.getElementById('bulk-table-body');

    if (resultsArea && statsEl && tbody) {
      const approved = txList.filter((t) => t.decision === 'APPROVE').length;
      const review = txList.filter((t) => t.decision === 'REVIEW').length;
      const declined = txList.filter((t) => t.decision === 'DECLINE').length;

      statsEl.innerHTML = `
        <span class="text-slate-300">Total Audited: <strong class="text-white">${txList.length}</strong></span>
        <span class="text-emerald-400">Approved: <strong>${approved}</strong></span>
        <span class="text-amber-400">Review: <strong>${review}</strong></span>
        <span class="text-red-400">Declined: <strong>${declined}</strong></span>
      `;

      tbody.innerHTML = txList
        .map((t) => {
          const badge =
            t.decision === 'DECLINE'
              ? 'bg-red-500/15 text-red-400 border-red-500/30'
              : t.decision === 'REVIEW'
              ? 'bg-amber-500/15 text-amber-400 border-amber-500/30'
              : 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30';
          const primaryReason =
            Array.isArray(t.reasons) && t.reasons.length
              ? t.reasons[0]
              : 'Clean behavioral & velocity profile';
          return `
            <tr class="hover:bg-slate-800/50">
              <td class="py-2.5 px-3 font-mono text-cyan-400 cursor-pointer underline" onclick="openTxModal('${escapeHtml(t.transaction_id)}')">${escapeHtml(t.transaction_id)}</td>
              <td class="py-2.5 px-3 text-white">${escapeHtml(t.full_name)}</td>
              <td class="py-2.5 px-3 text-slate-300">${escapeHtml(t.email || '—')}</td>
              <td class="py-2.5 px-3 font-bold text-white">${t.risk_score}/100</td>
              <td class="py-2.5 px-3"><span class="px-2 py-0.5 rounded border text-[11px] font-bold ${badge}">${escapeHtml(t.decision)}</span></td>
              <td class="py-2.5 px-3 text-slate-300">${escapeHtml(getClassificationLabel(t))}</td>
              <td class="py-2.5 px-3 text-slate-400">${escapeHtml(primaryReason)}</td>
            </tr>
          `;
        })
        .join('');

      resultsArea.classList.remove('hidden');
    }

    await syncHistoryFromBackend();
    showTopToast(`Audited & saved ${parsedData.processed || txList.length} orders to database!`);
  } catch (err) {
    alert(`Bulk Audit Error: ${err.message}`);
  }
}

function exportAuditedExcel() {
  const sourceList =
    Array.isArray(lastBatchResults) && lastBatchResults.length
      ? lastBatchResults
      : getUniqueHistory();

  if (!sourceList.length) {
    alert('No audited transactions available to export. Upload a sheet or run an analysis first.');
    return;
  }

  const safeCell = (val) => {
    const str = val === null || val === undefined ? '' : String(val);
    return /^[=+\-@]/.test(str.trim()) ? `'${str}` : str;
  };

  const rows = sourceList.map((t) => ({
    'Order ID': safeCell(t.transaction_id),
    'Customer Name': safeCell(t.full_name),
    'Email': safeCell(t.email || ''),
    'Phone Number': safeCell(t.phone_number || ''),
    'Payment Mode': safeCell(t.payment_method || 'Prepaid'),
    'Order Amount': Number(t.amount || 0),
    'Risk Score (0-100)': Number(t.risk_score || 0),
    'Decision': safeCell(t.decision || 'APPROVE'),
    'Analyst Note': safeCell(t.analyst_note || ''),
    'Warehouse Dispatch Action': safeCell(
      t.warehouse_action ||
        (t.decision === 'DECLINE'
          ? 'HOLD DISPATCH — Cancel / Flag Fraud'
          : t.decision === 'REVIEW'
          ? 'HOLD — Verify via Phone / WhatsApp OTP'
          : 'SHIP IMMEDIATELY')
    ),
    'Fraud Typology': safeCell(getClassificationLabel(t)),
    'Risk Signals & Reason Codes': safeCell(
      Array.isArray(t.reasons) && t.reasons.length
        ? t.reasons.join(' | ')
        : 'Clean behavioral & velocity profile'
    ),
    'Audited At (UTC)': safeCell((t.timestamp || t.created_at || '').replace('T', ' ').slice(0, 19))
  }));

  const worksheet = XLSX.utils.json_to_sheet(rows);
  worksheet['!cols'] = [
    { wch: 18 }, { wch: 22 }, { wch: 26 }, { wch: 16 }, { wch: 14 }, { wch: 14 },
    { wch: 16 }, { wch: 12 }, { wch: 28 }, { wch: 36 }, { wch: 24 }, { wch: 48 }, { wch: 20 }
  ];

  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, worksheet, 'Warehouse Dispatch Audit');
  const dateStamp = new Date().toISOString().slice(0, 10);
  XLSX.writeFile(workbook, `FraudShield_Warehouse_Dispatch_${dateStamp}.xlsx`);
  showTopToast(`Exported ${rows.length} audited orders to Excel!`);
}

// ==========================================
// NAVIGATION, SETTINGS & ANALYTICS
// ==========================================
function switchTab(tab) {
  ['simulator', 'bulk', 'analytics', 'settings', 'admin'].forEach(t => {
    document.getElementById(`view-${t}`)?.classList.toggle('hidden', t !== tab);
    const btn = document.getElementById(`tab-${t}`);
    if (btn) {
      btn.className = t === tab
        ? 'px-3.5 py-2 rounded-lg text-sm font-semibold bg-cyan-500 text-slate-950 cursor-pointer'
        : t === 'admin'
        ? 'px-3.5 py-2 rounded-lg text-sm font-medium text-amber-400 hover:text-amber-300 cursor-pointer'
        : 'px-3.5 py-2 rounded-lg text-sm font-medium text-slate-400 hover:text-white cursor-pointer';
    }
  });
  if (tab === 'analytics') renderAnalytics();
  if (tab === 'settings') {
    document.getElementById('cfg-decline').value = settings.decline;
    document.getElementById('cfg-review').value = settings.review;
    document.getElementById('cfg-whitelist').value = settings.whitelist;
  }
}

function saveSettings() {
  settings.decline = Number(document.getElementById('cfg-decline').value) || 65;
  settings.review = Number(document.getElementById('cfg-review').value) || 35;
  settings.whitelist = document.getElementById('cfg-whitelist').value || '';
  localStorage.setItem('fraud_settings', JSON.stringify(settings));
  showTopToast('Thresholds and VIP Whitelist saved!');
}

function setLogFilter(type) {
  currentFilter = type;
  document.getElementById('clear-filter-btn')?.classList.toggle('hidden', type === 'ALL');
  const headerEl = document.getElementById('log-header');
  if (headerEl) {
    if (isViewingArchivedLogs) {
      headerEl.innerText = `Cleared Logs History (30-Day Retention)`;
    } else {
      headerEl.innerText = type === 'ALL' ? 'Recent Analyzed Transactions' : `Filtered: ${type}`;
    }
  }
  renderHistory();
}

function renderAnalytics() {
  const unique = getUniqueHistory();
  const navCount = document.getElementById('nav-count');
  if (navCount) navCount.innerText = unique.length;

  const total = unique.length;
  const declined = unique.filter(h => h.decision === 'DECLINE');
  const rev = declined.reduce((s, x) => s + Number(x.amount || 0), 0);
  const counts = {};
  unique.forEach(h => {
    const label = getClassificationLabel(h);
    if (!label.startsWith('Legitimate')) {
      counts[label] = (counts[label] || 0) + 1;
    }
  });
  const sorted = Object.entries(counts).sort((a, b) => b[1] - a[1]);

  document.getElementById('kpi-total').innerText = total;
  document.getElementById('kpi-rate').innerText = `${total ? Math.round((declined.length / total) * 100) : 0}%`;
  document.getElementById('kpi-revenue').innerText = `$${rev.toFixed(2)}`;
  document.getElementById('kpi-threat').innerText = sorted[0]?.[0] || 'None Detected';
  document.getElementById('breakdown-bars').innerHTML = !sorted.length
    ? '<p class="text-slate-500">No fraud typologies flagged yet.</p>'
    : sorted.map(([label, count]) => {
        const pct = Math.round((count / total) * 100);
        return `<div onclick="setLogFilter('${escapeHtml(label)}')" class="cursor-pointer"><div class="flex justify-between mb-1"><span class="text-slate-200 font-medium">${escapeHtml(label)}</span><span>${count} (${pct}%)</span></div><div class="w-full h-2.5 bg-slate-950 rounded-full"><div class="h-full bg-cyan-500 rounded-full" style="width:${pct}%"></div></div></div>`;
      }).join('');
}

function renderHistory() {
  const tbody = document.getElementById('history-body');
  if (!tbody) return;

  const uniqueList = getUniqueHistory();
  const navCount = document.getElementById('nav-count');
  if (navCount) navCount.innerText = uniqueList.length;

  const searchInput = document.getElementById('search-box');
  const searchVal = (searchInput?.value || '').trim().toLowerCase();

  const filtered = uniqueList.filter((t) => {
    const classification = getClassificationLabel(t);
    const matchesFilter =
      !currentFilter ||
      currentFilter === 'ALL' ||
      t.decision === currentFilter ||
      classification === currentFilter;

    const matchesSearch =
      !searchVal ||
      String(t.transaction_id || '').toLowerCase().includes(searchVal) ||
      String(t.full_name || '').toLowerCase().includes(searchVal) ||
      String(t.email || '').toLowerCase().includes(searchVal) ||
      String(t.phone_number || '').toLowerCase().includes(searchVal) ||
      String(t.analyst_note || '').toLowerCase().includes(searchVal);

    return matchesFilter && matchesSearch;
  });

  if (!filtered.length) {
    const emptyMsg = isViewingArchivedLogs
      ? 'No cleared logs in the 30-day archive.'
      : 'No analyzed transactions in this workspace yet. Run the Simulator, upload a sheet, or trigger a Shopify order.';
    tbody.innerHTML = `<tr><td colspan="9" class="py-6 px-4 text-center text-slate-500">${emptyMsg}</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map((t) => {
      const classification = getClassificationLabel(t);
      const decisionColor =
        t.decision === 'DECLINE'
          ? 'text-red-400'
          : t.decision === 'REVIEW'
          ? 'text-amber-400'
          : 'text-emerald-400';

      const analystNoteBadge = t.analyst_note
        ? `<div class="text-[11px] text-cyan-300 mt-0.5 truncate max-w-[180px]" title="${escapeHtml(t.analyst_note)}">💬 ${escapeHtml(t.analyst_note)}</div>`
        : '';

      const syncText = t.shopify_sync_status
        ? `<span class="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/20 text-[11px]">${escapeHtml(t.shopify_sync_status)}</span>`
        : `<span class="text-slate-600">—</span>`;

      return `
        <tr onclick="openTxModal('${escapeHtml(t.transaction_id)}')" class="hover:bg-slate-800/50 cursor-pointer transition">
          <td class="py-3 px-3 font-mono text-xs text-cyan-400 underline">${escapeHtml(t.transaction_id)}</td>
          <td class="py-3 px-3 text-xs text-slate-200">${escapeHtml(t.full_name || 'Unknown')}</td>
          <td class="py-3 px-3 text-xs text-slate-400">${escapeHtml(t.email || '—')}</td>
          <td class="py-3 px-3 text-xs text-slate-300">${escapeHtml(t.phone_number || '—')}</td>
          <td class="py-3 px-3 text-xs font-semibold text-white">$${Number(t.amount || 0).toFixed(2)}</td>
          <td class="py-3 px-3 text-xs font-bold text-white">${t.risk_score ?? 0}</td>
          <td class="py-3 px-3 text-xs">
            <div class="font-black ${decisionColor}">${escapeHtml(t.decision || 'APPROVE')}</div>
            ${analystNoteBadge}
          </td>
          <td class="py-3 px-3 text-xs text-slate-300">${escapeHtml(classification)}</td>
          <td class="py-3 px-3 text-xs">${syncText}</td>
        </tr>
      `;
    })
    .join('');
}

async function clearHistory() {
  if (!confirm('Move all current logs to Cleared History? They will stay accessible for 30 days before automatically vanishing.')) return;
  try {
    const res = await fetch(`${API_BASE}/api/transactions/clear`, {
      method: 'POST',
      headers: { 'x-api-key': MERCHANT_API_KEY }
    });
    if (!res.ok) throw new Error('Failed to archive logs on server');
    history = [];
    isViewingArchivedLogs = false;
    localStorage.removeItem('fraud_history');
    setLogFilter('ALL');
    renderAnalytics();
    showTopToast('Logs moved to 30-day Cleared History.');
  } catch (err) {
    alert(`Clear Logs Error: ${err.message}`);
  }
}

async function viewClearedArchive() {
  try {
    const res = await fetch(`${API_BASE}/api/transactions/archived`, {
      headers: { 'x-api-key': MERCHANT_API_KEY }
    });
    if (!res.ok) throw new Error('Could not load 30-day cleared history');
    const data = await res.json();
    isViewingArchivedLogs = true;
    history = Array.isArray(data.transactions) ? data.transactions : [];
    const headerEl = document.getElementById('log-header');
    if (headerEl) headerEl.innerText = `Cleared Logs History (Auto-vanishes after 30 days • ${history.length})`;
    renderHistory();
    showTopToast('Viewing 30-day cleared history. Click Refresh Feed to return to active logs.');
  } catch (err) {
    alert(err.message);
  }
}

// ==========================================
// FOUNDER ADMIN OVERVIEW
// ==========================================
async function loadAdminOverview() {
  const input = document.getElementById('admin-secret-input');
  const secret = (input?.value || sessionStorage.getItem('fraudshield_admin_secret') || '').trim();
  if (!secret) {
    alert('Please enter your Admin Master Secret.');
    return;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/overview`, {
      headers: { 'X-Admin-Secret': secret }
    });
    const rawText = await res.text();
    const data = rawText ? JSON.parse(rawText) : {};
    if (!res.ok) throw new Error(data.detail || `Access denied (${res.status})`);

    sessionStorage.setItem('fraudshield_admin_secret', secret);
    document.getElementById('admin-locked-notice')?.classList.add('hidden');
    document.getElementById('admin-content-area')?.classList.remove('hidden');

    document.getElementById('admin-kpi-stores').textContent = data.total_merchants ?? 0;
    document.getElementById('admin-kpi-leads').textContent = data.total_leads ?? 0;
    document.getElementById('admin-kpi-orders').textContent = data.total_platform_orders ?? 0;
    document.getElementById('admin-kpi-blocked').textContent = `$${Number(data.total_blocked_revenue || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

    const merchantsBody = document.getElementById('admin-merchants-body');
    if (merchantsBody) {
      const plans = ['Free Risk Audit', 'D2C Growth Plan', 'Offline Desktop'];
      merchantsBody.innerHTML = (data.merchants || [])
        .map((m) => {
          const currentTier = plans.includes(m.plan_tier) ? m.plan_tier : 'Free Risk Audit';
          const tierBadge =
            currentTier === 'D2C Growth Plan'
              ? 'bg-cyan-500/15 text-cyan-300 border-cyan-500/40'
              : currentTier === 'Offline Desktop'
              ? 'bg-amber-500/15 text-amber-300 border-amber-500/40'
              : 'bg-slate-800 text-slate-300 border-slate-700';

          const optionsHtml = plans
            .map((p) => `<option value="${p}" ${p === currentTier ? 'selected' : ''}>${p}</option>`)
            .join('');

          return `
            <tr class="hover:bg-slate-900/70">
              <td class="py-2.5 px-3 font-mono text-slate-400">#${m.id}</td>
              <td class="py-2.5 px-3 font-semibold text-white">${escapeHtml(m.store_name)}</td>
              <td class="py-2.5 px-3 text-slate-300">${escapeHtml(m.email)}</td>
              <td class="py-2.5 px-3"><span class="px-2 py-0.5 rounded border text-[11px] font-semibold ${tierBadge}">${currentTier}</span></td>
              <td class="py-2.5 px-3 font-mono text-cyan-400">${escapeHtml(m.api_key)}</td>
              <td class="py-2.5 px-3 font-bold text-emerald-400">${m.total_orders}</td>
              <td class="py-2.5 px-3">
                <select onchange="toggleMerchantPlan(${m.id}, this.value)" class="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-[11px] text-white cursor-pointer">
                  ${optionsHtml}
                </select>
              </td>
            </tr>
          `;
        })
        .join('') || `<tr><td colspan="7" class="py-4 px-3 text-center text-slate-500">No stores registered yet.</td></tr>`;
    }

    const leadsBody = document.getElementById('admin-leads-body');
    if (leadsBody) {
      leadsBody.innerHTML = (data.leads || [])
        .map(
          (l) => `
          <tr class="hover:bg-slate-900/70">
            <td class="py-2.5 px-3 font-mono text-slate-400">#${l.id}</td>
            <td class="py-2.5 px-3 font-semibold text-cyan-300">${escapeHtml(l.store_url)}</td>
            <td class="py-2.5 px-3 text-slate-300">${escapeHtml(l.platform || 'Shopify')}</td>
            <td class="py-2.5 px-3 text-white">${escapeHtml(l.contact)}</td>
            <td class="py-2.5 px-3 text-amber-300">${escapeHtml(l.monthly_volume || '—')}</td>
            <td class="py-2.5 px-3 text-slate-400">${(l.created_at || '').replace('T', ' ').slice(0, 19)}</td>
          </tr>
        `
        )
        .join('') || `<tr><td colspan="6" class="py-4 px-3 text-center text-slate-500">No audit leads submitted yet.</td></tr>`;
    }

    showTopToast('Admin Control Center unlocked!');
  } catch (err) {
    alert(`Admin Unlock Error: ${err.message}`);
  }
}

async function toggleMerchantPlan(merchantId, targetPlan) {
  const secret = (document.getElementById('admin-secret-input')?.value || sessionStorage.getItem('fraudshield_admin_secret') || '').trim();
  if (!secret) {
    alert('Admin secret missing. Unlock Admin first.');
    return;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/merchants/${merchantId}/plan`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Admin-Secret': secret
      },
      body: JSON.stringify({ plan_tier: targetPlan })
    });
    const rawText = await res.text();
    const data = rawText ? JSON.parse(rawText) : {};
    if (!res.ok) throw new Error(data.detail || `Plan update failed (${res.status})`);

    await loadAdminOverview();
    showTopToast(`Store #${merchantId} updated to ${targetPlan}!`);
  } catch (err) {
    alert(`Plan Update Error: ${err.message}`);
  }
}

// ==========================================
// LIVE BACKEND POLLING & INITIALIZATION
// ==========================================
async function syncHistoryFromBackend(notifyOnManual = false) {
  if (isViewingArchivedLogs && !notifyOnManual) return;
  try {
    const res = await fetch(`${API_BASE}/api/transactions`, {
      headers: { 'x-api-key': MERCHANT_API_KEY }
    });
    if (!res.ok) return;
    const data = await res.json();
    if (Array.isArray(data.transactions)) {
      isViewingArchivedLogs = false;
      history = data.transactions;
      localStorage.setItem('fraud_history', JSON.stringify(history));
      const headerEl = document.getElementById('log-header');
      if (headerEl && currentFilter === 'ALL') {
        headerEl.innerText = 'Recent Analyzed Transactions';
      }
      renderHistory();
      renderAnalytics();
      if (notifyOnManual) showTopToast(`Synced ${getUniqueHistory().length} active orders from database.`);
    }
  } catch (err) {
    console.info('Running in offline browser mode.');
  }
}

refreshMerchantBadge();
renderHistory();
renderAnalytics();
syncHistoryFromBackend();
setInterval(() => syncHistoryFromBackend(false), 10000);
document.title = `FraudShield AI — ${ACTIVE_STORE_NAME} Control Center`;

// ==========================================
// SHADOW MODE & DISPUTE PACK EXPORTERS
// ==========================================
let shadowDebounceTimer = null;

function badgeForDecision(dec) {
  const d = (dec || 'APPROVE').toUpperCase();
  if (d === 'DECLINE') {
    return `<span class="px-2 py-0.5 rounded-md text-xs font-semibold bg-rose-500/20 text-rose-300 border border-rose-500/30">DECLINE</span>`;
  }
  if (d === 'REVIEW') {
    return `<span class="px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/20 text-amber-300 border border-amber-500/30">REVIEW</span>`;
  }
  return `<span class="px-2 py-0.5 rounded-md text-xs font-semibold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">APPROVE</span>`;
}

function onShadowSliderChange() {
  const revSlider = document.getElementById('shadowReviewSlider');
  const decSlider = document.getElementById('shadowDeclineSlider');
  if (!revSlider || !decSlider) return;

  let revVal = parseInt(revSlider.value, 10);
  let decVal = parseInt(decSlider.value, 10);

  if (revVal >= decVal) {
    revVal = Math.max(10, decVal - 5);
    revSlider.value = revVal;
  }

  document.getElementById('shadowReviewVal').textContent = revVal;
  document.getElementById('shadowDeclineVal').textContent = decVal;

  clearTimeout(shadowDebounceTimer);
  shadowDebounceTimer = setTimeout(runShadowSimulation, 220);
}

async function runShadowSimulation() {
  const revSlider = document.getElementById('shadowReviewSlider');
  const decSlider = document.getElementById('shadowDeclineSlider');
  if (!revSlider || !decSlider) return;

  const payload = {
    review_threshold: parseInt(revSlider.value, 10),
    decline_threshold: parseInt(decSlider.value, 10),
  };

  try {
    const res = await fetch(`${API_BASE}/api/rules/shadow-simulate`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-API-Key': MERCHANT_API_KEY,
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) return;
    const data = await res.json();

    document.getElementById('simTotalOrders').textContent = data.total_evaluated;
    document.getElementById('simFlippedCount').textContent = `${data.flipped_count} decisions changed`;

    const delta = data.gmv_delta || 0;
    const deltaEl = document.getElementById('simGmvDelta');
    deltaEl.textContent = `${delta >= 0 ? '+' : '-'}₹${Math.abs(delta).toLocaleString('en-IN')}`;
    deltaEl.className = `text-2xl font-bold mt-1 ${delta >= 0 ? 'text-emerald-400' : 'text-rose-400'}`;

    document.getElementById('simApprovedGmv').textContent = `Shadow Approved: ₹${(data.shadow_approved_gmv || 0).toLocaleString('en-IN')}`;
    document.getElementById('simApproveShift').textContent = `${data.live_counts.APPROVE || 0} → ${data.shadow_counts.APPROVE || 0}`;
    document.getElementById('simDeclineShift').textContent = `${data.live_counts.DECLINE || 0} → ${data.shadow_counts.DECLINE || 0}`;

    const tbody = document.getElementById('shadowDiffTableBody');
    if (!data.flipped_orders || data.flipped_orders.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" class="px-4 py-6 text-center text-slate-500">No historical orders change decision under these cutoffs.</td></tr>`;
      return;
    }

    tbody.innerHTML = data.flipped_orders
      .map(
        (o) => `
        <tr class="hover:bg-slate-900/60">
          <td class="px-4 py-3 font-mono text-xs text-indigo-300">${escapeHtml(o.transaction_id)}</td>
          <td class="px-4 py-3">${escapeHtml(o.full_name)} <span class="text-xs text-slate-500">(${escapeHtml(o.payment_method)})</span></td>
          <td class="px-4 py-3 font-medium">₹${Number(o.amount).toLocaleString('en-IN')}</td>
          <td class="px-4 py-3 font-bold text-white">${o.risk_score}/100</td>
          <td class="px-4 py-3">${badgeForDecision(o.live_decision)}</td>
          <td class="px-4 py-3">${badgeForDecision(o.shadow_decision)}</td>
        </tr>`
      )
      .join('');
  } catch (err) {
    console.error('Shadow simulation error:', err);
  }
}

async function applyShadowToLive() {
  const revVal = parseInt(document.getElementById('shadowReviewSlider').value, 10);
  const decVal = parseInt(document.getElementById('shadowDeclineSlider').value, 10);
  const cfgRev = document.getElementById('cfg-review');
  const cfgDec = document.getElementById('cfg-decline');

  if (cfgRev) cfgRev.value = revVal;
  if (cfgDec) cfgDec.value = decVal;
  saveSettings();
}

document.addEventListener('DOMContentLoaded', () => {
  if (document.getElementById('shadowReviewSlider')) {
    runShadowSimulation();
  }
});

function exportDisputePack(orderIdFromRow = '') {
  const inputEl = document.getElementById('disputeOrderIdInput');
  const orderId = (orderIdFromRow || (inputEl ? inputEl.value : '')).trim();

  if (!orderId) {
    alert('Enter or select an Order ID first to generate its chargeback evidence pack.');
    return;
  }

  const url = `${API_BASE}/api/disputes/generate-pack?transaction_id=${encodeURIComponent(orderId)}&api_key=${encodeURIComponent(MERCHANT_API_KEY)}`;
  window.open(url, '_blank', 'noopener');
}

function exportCurrentModalDisputePack() {
  const idSpan = document.getElementById('modal-tx-id');
  const spanText = idSpan ? idSpan.textContent : '';
  const match = spanText.match(/\b(TXN-[A-Za-z0-9_-]+|ORD-[A-Za-z0-9_-]+|#\d+[A-Za-z0-9_-]*)\b/);
  const txId = (window.activeCaseTransactionId || (match ? match[1] : '')).trim();

  if (!txId) {
    alert('Could not detect the active Transaction ID in this modal.');
    return;
  }

  exportDisputePack(txId);
}

async function saveShopifyIntegration() {
  const shopDomain = (document.getElementById('shopifyDomainInput')?.value || '').trim();
  const shopifyToken = (document.getElementById('shopifyTokenInput')?.value || '').trim();
  const shopifyWebhookSecret = (document.getElementById('shopifyWebhookSecretInput')?.value || '').trim();
  const statusEl = document.getElementById('shopifyConnectStatus');

  if (!shopDomain || !shopifyToken) {
    alert('Enter both your .myshopify.com store domain and Admin API credentials.');
    return;
  }

  const res = await fetch(`${API_BASE}/api/integrations/shopify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-API-Key': MERCHANT_API_KEY },
    body: JSON.stringify({
      shop_domain: shopDomain,
      shopify_access_token: shopifyToken,
      shopify_webhook_secret: shopifyWebhookSecret,
    }),
  });

  if (res.ok) {
    const data = await res.json();
    if (statusEl) statusEl.textContent = `Connected to ${data.shop_domain} — Auto-Tag, Hold & HMAC active.`;
    showTopToast(`✓ Shopify integration saved for ${data.shop_domain}`);
  } else {
    alert('Failed to save Shopify credentials. Check your API key and try again.');
  }
}