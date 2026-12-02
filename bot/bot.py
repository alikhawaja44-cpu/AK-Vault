"""AK Vault WhatsApp bot: AK WA webhook -> Gemini -> Firestore entry -> WhatsApp reply.

Send the bot number a text ("paid 1500 for petrol from HBL"), a payment
screenshot, a PDF receipt or a voice note. It records the expense/income in
AK Vault and adjusts the account balance, exactly like the app does.
Commands: help, balance, month, undo.  Stdlib only.
"""
import base64, datetime as dt, hashlib, hmac, json, os, re, threading, time, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

E = os.environ.get
PROJECT = E("FIREBASE_PROJECT", "leanaxis-accounts")
FB_KEY = E("FIREBASE_API_KEY", "")
AKWA_URL = E("AKWA_URL", "http://ak-wa:8080").rstrip("/")
AKWA_KEY = E("AKWA_API_KEY", "")
AKWA_INSTANCE = E("AKWA_INSTANCE", "vault")
SECRET = E("WEBHOOK_SECRET", "")
ALLOWED = {re.sub(r"\D", "", n) for n in E("ALLOWED_NUMBERS", "").split(",") if n.strip()}
GEMINI_KEY = E("GEMINI_API_KEY", "")
MODELS = [m.strip() for m in E("GEMINI_MODELS", "gemini-flash-latest,gemini-flash-lite-latest").split(",") if m.strip()]
BOT_EMAIL, BOT_PASSWORD = E("BOT_EMAIL", ""), E("BOT_PASSWORD", "")  # Firebase user for the bot (needed once rules are locked)
DEFAULT_ACCOUNT = E("DEFAULT_ACCOUNT", "")  # account name used when the message names none
CURRENCY = E("CURRENCY", "Rs")
SYNC = bool(E("VERCEL"))
TRIGGER = E("TRIGGER", "jin").strip()  # only messages containing this word are handled ("" = all)
TRIGGER_RE = re.compile(rf"\b{re.escape(TRIGGER)}\b", re.I) if TRIGGER else None  # Vercel sets VERCEL=1
try: TZ = ZoneInfo(E("BOT_TZ", "Asia/Karachi"))  # not "TZ": Vercel/AWS set TZ=":UTC", which ZoneInfo rejects
except Exception: print("bad BOT_TZ, using Asia/Karachi", flush=True); TZ = ZoneInfo("Asia/Karachi")

DOCS = f"projects/{PROJECT}/databases/(default)/documents"
FS = f"https://firestore.googleapis.com/v1/{DOCS}"
CATS = ["food", "fuel", "bills", "shopping", "entertainment", "health", "education", "travel", "groceries", "other"]
INCOME_CATS = ["salary", "freelance", "business", "rental", "gift", "investment", "other"]
MAX_AMOUNT = float(E("MAX_AMOUNT", "5000000"))  # sanity cap per entry
MEDIA_OK = ("image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic", "application/pdf", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/wav")
MAX_MEDIA = 15_000_000  # Gemini inline limit is ~20 MB
_seen, _seen_lock = {}, threading.Lock()  # message ids already handled (cold-start duplicates)


def http(method, url, body=None, headers=None, raw=False, timeout=60):
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    # Cloudflare (in front of wa.aknubes.com) blocks the default "Python-urllib" agent with 403.
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", "User-Agent": "AK-Vault-Bot/1.0", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = r.read()
    except urllib.error.HTTPError as e:
        body_ = e.read(); e.read = lambda *a: body_  # keep the body readable for callers (ALREADY_EXISTS checks)
        print(f"HTTP {e.code} from {url.split('?')[0]}: {body_[:300]!r}", flush=True)
        raise
    return out if raw else json.loads(out or b"{}")


# ---------- Firestore REST (typed values) ----------
_tok = {"id": "", "exp": 0}
_tok_lock = threading.Lock()


def auth():
    """Bearer header for the bot's Firebase user; empty when no login is configured."""
    if not BOT_EMAIL: return {}
    with _tok_lock:
        if time.time() > _tok["exp"]:
            r = http("POST", f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FB_KEY}",
                     {"email": BOT_EMAIL, "password": BOT_PASSWORD, "returnSecureToken": True})
            _tok.update(id=r["idToken"], exp=time.time() + int(r.get("expiresIn", 3600)) - 300)
        return {"Authorization": "Bearer " + _tok["id"]}


def enc(v):
    if isinstance(v, bool): return {"booleanValue": v}
    if isinstance(v, (int, float)): return {"doubleValue": float(v)}
    if v is None: return {"nullValue": None}
    if isinstance(v, list): return {"arrayValue": {"values": [enc(x) for x in v]}}
    return {"stringValue": str(v)}


def dec(v):
    k, x = next(iter(v.items()))
    if k in ("integerValue", "doubleValue"): return float(x)
    if k == "arrayValue": return [dec(i) for i in x.get("values", [])]
    if k == "mapValue": return {a: dec(b) for a, b in x.get("fields", {}).items()}
    return x


def fs_list(col):
    docs, tok = [], ""
    while True:
        r = http("GET", f"{FS}/ak_vault_{col}?pageSize=300&key={FB_KEY}" + (f"&pageToken={urllib.parse.quote(tok)}" if tok else ""), headers=auth())
        docs += [{"id": d["name"].rsplit("/", 1)[1], "_ut": d.get("updateTime"), **{k: dec(v) for k, v in d.get("fields", {}).items()}} for d in r.get("documents", [])]
        tok = r.get("nextPageToken")
        if not tok: return docs


def fs_since(col, date, month_only=True):
    """Docs dated from 'YYYY-MM-01' to today, same month (single-field range: no composite index needed; future-dated rows skipped)."""
    q = {"structuredQuery": {"from": [{"collectionId": f"ak_vault_{col}"}],
                             "where": {"fieldFilter": {"field": {"fieldPath": "date"}, "op": "GREATER_THAN_OR_EQUAL", "value": {"stringValue": date}}}}}
    rows = http("POST", f"https://firestore.googleapis.com/v1/{DOCS}:runQuery?key={FB_KEY}", q, auth())
    today = str(dt.datetime.now(TZ).date())
    docs = [{"id": x["document"]["name"].rsplit("/", 1)[1], **{k: dec(v) for k, v in x["document"].get("fields", {}).items()}}
            for x in (rows if isinstance(rows, list) else []) if "document" in x]
    return [x for x in docs if (not month_only or str(x.get("date", ""))[:7] == date[:7]) and str(x.get("date", "")) <= today]


def budget_note(cat):
    """'⚠️ Food: 85% of budget' once a category passes 80% this month; '' otherwise."""
    b = next((b for b in fs_list("budgets") if b.get("category") == cat and float(b.get("limit") or 0) > 0), None)
    if not b: return ""
    spent = sum(float(e.get("amount") or 0) for e in fs_since("expenses", dt.datetime.now(TZ).strftime("%Y-%m-01")) if e.get("category") == cat)
    pct, lim = spent / float(b["limit"]) * 100, float(b["limit"])
    if pct < 80: return ""
    return (f"\n🚨 *{cat} budget exceeded*: {CURRENCY} {spent:,.0f} of {CURRENCY} {lim:,.0f}" if pct > 100
            else f"\n⚠️ {cat}: {pct:.0f}% of this month's budget used ({CURRENCY} {lim - spent:,.0f} left)")


def due_rows(days):
    now = dt.datetime.now(TZ).date()
    soon = str(now + dt.timedelta(days=days))
    rows = [(r.get("nextDate", ""), r.get("name") or "Recurring", float(r.get("amount") or 0)) for r in fs_list("recurring")
            if not r.get("paused") and r.get("nextDate") and r["nextDate"] <= soon]
    rows += [(d.get("dueDate"), f"{'Pay' if d.get('type') == 'i_owe' else 'Collect from'} {d.get('person')}", float(d.get("amount") or 0))
             for d in fs_list("debts") if not d.get("settled") and d.get("dueDate") and d["dueDate"] <= soon]
    return sorted(rows), str(now)


def fs_commit(writes):
    return http("POST", f"https://firestore.googleapis.com/v1/projects/{PROJECT}/databases/(default)/documents:commit?key={FB_KEY}", {"writes": writes}, auth())


def balance_write(acc_id, delta):  # atomic increment, safe against the app writing at the same time
    return {"transform": {"document": f"{DOCS}/ak_vault_accounts/{acc_id}",
                          "fieldTransforms": [{"fieldPath": "balance", "increment": {"doubleValue": float(delta)}}]}}


# ---------- AI extraction ----------
PROMPT = """You turn a personal-finance WhatsApp message (text, payment screenshot, receipt, PDF or voice note) into JSON.
Today is {today} ({tz}). Accounts: {accounts}. Expense categories: {cats}. Income categories: {icats}.
People with open debts: {people}.
If the user is stating how much money is CURRENTLY in accounts (e.g. "HBL 150000, Meezan 40k", "jazzcash has 3000 now"),
return {{"kind":"set_balances","balances":[{{"account":exact account name from the list,"balance":number}}]}} instead.
Moving money between the user's OWN accounts (e.g. "5000 HBL to JazzCash", "moved 10k from Meezan to cash") is
{{"kind":"transfer","amount":number,"from":exact account name,"to":exact account name,"note":""}}.
Return ONLY JSON: {{"kind":"expense"|"income"|"lend"|"borrow"|"transfer"|"ask"|"ignore","name":short merchant/description,"amount":number,
"date":"YYYY-MM-DD","category":one category id,"account":exact account name from the list or "","person":the other PERSON's name if money went to/came from a person (not a shop/company) else "","note":short extra detail}}
Rules: for a payment/transfer screenshot use the final paid amount (not balance); "received/salary/got paid" = income;
"lent/gave loan/udhaar diya" = lend; "borrowed/took loan/udhaar liya" = borrow; a transfer TO a person = expense with person set; money FROM a person = income with person set;
date defaults to today; match the account by bank/wallet named in the message or screenshot (e.g. JazzCash, Easypaisa, HBL, Meezan);
kind "ask" if it is a question, a request (open/rename an account, remember something, a report or statement) or chat rather than a new transaction;
kind "ignore" only if it has nothing to do with money; for a voice note, kind "ignore" unless the speaker says the word "jin"; if the image shows several separate payments return a JSON array of these objects. Message text: {text}"""


def ai_extract(text, media, mime, accounts, people=()):
    parts = [{"text": PROMPT.format(today=dt.datetime.now(TZ).date(), tz=TZ.key, accounts=[a.get("name") for a in accounts], people=list(people) or "none",
                                    cats=CATS, icats=INCOME_CATS, text=text or "(none)")}]
    if media: parts.append({"inline_data": {"mime_type": mime.split(";")[0], "data": base64.b64encode(media).decode()}})
    return gemini_json(parts, 0)


def to_amount(v):
    """1500 | '1,500' | 'Rs. 1,500' | '1.5k' | '2 lakh' | '-500' -> float (0 if none)."""
    if isinstance(v, (int, float)): return float(v)
    m = re.search(r"(-?\d[\d,]*(?:\.\d+)?)\s*(k|lac|lakh|crore|cr)?\b", str(v or ""), re.I)  # keeps "-": balances can be overdrawn
    return float(m[1].replace(",", "")) * {"k": 1e3, "lac": 1e5, "lakh": 1e5, "crore": 1e7, "cr": 1e7}.get((m[2] or "").lower(), 1) if m else 0.0


def quick_parse(text):
    """No-AI fallback for plain texts like '1500 petrol' or '+50000 salary'."""
    ms = list(re.finditer(r"(\+)?\s*(\d[\d,]*(?:\.\d+)?\s*(?:k|lac|lakh|crore|cr)?\b)", text or "", re.I))
    if not ms: return None
    m = max(ms, key=lambda x: to_amount(x.group(2)))  # "2 coffees 500" -> 500
    words = re.sub(re.escape(m.group(0)), " ", text).strip(" -:") or "Expense"
    low = words.lower()
    income = bool(m.group(1)) or any(w in low for w in ("salary", "received", "income", "got paid"))
    keys = {"fuel": ("petrol", "fuel", "uber", "careem", "indrive", "taxi", "bus"), "groceries": ("grocery", "groceries", "mart"),
            "food": ("food", "lunch", "dinner", "breakfast", "tea", "coffee", "restaurant", "foodpanda"),
            "bills": ("bill", "electric", "gas", "internet", "mobile", "load", "wapda"), "health": ("doctor", "medicine", "pharmacy"),
            "shopping": ("shopping", "daraz", "clothes", "shoes"), "travel": ("flight", "hotel", "ticket"), "education": ("fee", "course", "book")}
    cat = next((c for c, ks in keys.items() if any(k in low for k in ks)), "other")
    return {"kind": "income" if income else "expense", "name": words[:60], "amount": to_amount(m.group(2)),
            "date": str(dt.datetime.now(TZ).date()), "category": "salary" if income and "salary" in low else ("other" if income else cat),
            "account": "", "note": ""}


# ---------- recording ----------
def pick_account(accounts, name, text=""):
    named = next((a for a in sorted(accounts, key=lambda a: -len(str(a.get("name", "")))) if a.get("name") and re.search(rf"\b{re.escape(str(a['name']).lower())}\b", text.lower())), None)
    if named and not name: return named
    for want in (name, DEFAULT_ACCOUNT):
        if want:
            a = next((a for a in accounts if a.get("name", "").lower() == want.lower()), None) or \
                next((a for a in accounts if want.lower() in a.get("name", "").lower()), None)
            if a: return a
    return accounts[0] if len(accounts) == 1 else None


def match_debt(debts, person, dtype):
    p = str(person or "").strip().lower()
    if len(p) < 2: return None
    hits = [d for d in debts if d.get("type") == dtype and not d.get("settled") and float(d.get("amount") or 0) > 0
            and name_match(p, str(d.get("person", "")).lower())]
    return sorted(hits, key=lambda d: (str(d.get("person", "")).lower() != p, str(d.get("dueDate") or "9999")))[0] if hits else None


COMMON = {"muhammad", "mohammad", "muhammed", "mohd", "m", "ali", "ahmed", "ahmad", "khan", "syed", "sheikh", "malik", "bhai", "sahab", "mr", "bibi"}


def name_match(a, b):
    """Whole words, and every word of the shorter name in the longer: 'Muhammad Bilal' != 'Muhammad Usman'."""
    wa, wb = set(a.split()), set(b.split())
    short, long_ = sorted((wa, wb), key=len)
    if not short or not short <= long_: return False
    return a == b or bool(short - COMMON)  # "Muhammad" alone is too common to match anyone


def find_acc(accounts, name):
    n = str(name or "").strip().lower()
    return next((a for a in accounts if str(a.get("name", "")).lower() == n), None) or \
        next((a for a in accounts if n and n in str(a.get("name", "")).lower()), None)


def record_transfer(sender, msg_id, tx, accounts):
    amt, a, b = abs(to_amount(tx.get("amount"))), find_acc(accounts, tx.get("from")), find_acc(accounts, tx.get("to"))
    if not (a and b) or a["id"] == b["id"]:
        return "↔️ Which two accounts? e.g. *jin 5000 HBL to JazzCash*. Yours: " + ", ".join(str(x.get("name")) for x in accounts)
    if not 0 < amt <= MAX_AMOUNT: return "🤔 How much? e.g. *jin 5000 HBL to JazzCash*."
    doc_id = "wa_" + hashlib.sha1(msg_id.encode()).hexdigest()[:20]
    now = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    f = {"from": a["id"], "to": b["id"], "amount": amt, "note": ("WhatsApp " + str(tx.get("note") or "")).strip()[:200], "date": str(dt.datetime.now(TZ).date()), "createdAt": now}
    if not commit_once([{"update": {"name": f"{DOCS}/ak_vault_transfers/{doc_id}", "fields": {k: enc(v) for k, v in f.items()}}, "currentDocument": {"exists": False}},
                        balance_write(a["id"], -amt), balance_write(b["id"], amt)]): return None
    remember(sender, "transfers", doc_id)
    a["balance"], b["balance"] = float(a.get("balance") or 0) - amt, float(b.get("balance") or 0) + amt
    return (f"↔️ *Transfer saved* · {CURRENCY} {amt:,.0f}\n{a.get('name')} → {b.get('name')}\n"
            f"💰 {a.get('name')}: {CURRENCY} {a['balance']:,.0f} · {b.get('name')}: {CURRENCY} {b['balance']:,.0f}\n_Reply *undo* to remove._")


def record(sender, msg_id, tx, accounts, text="", debts=()):
    if tx.get("kind") == "transfer": return record_transfer(sender, msg_id, tx, accounts)
    amt = abs(to_amount(tx.get("amount")))
    if tx.get("kind") in ("expense", "income", "lend", "borrow") and not amt <= MAX_AMOUNT:
        return f"🤔 {CURRENCY} {amt:,.0f} looks wrong. Type it instead, e.g. *1500 petrol HBL*."
    if tx.get("kind") not in ("expense", "income", "lend", "borrow") or not amt > 0:
        return "🤔 I couldn't find a transaction there. Try: *1500 petrol HBL* or send the payment screenshot."
    acc = pick_account(accounts, tx.get("account", ""), text)
    if not acc:
        return "🏦 Which account? Add it to the message (" + ", ".join(a.get("name", "") for a in accounts) + ") or set DEFAULT_ACCOUNT."
    t = dt.datetime.now(TZ).date()
    try:
        d0 = dt.date.fromisoformat(str(tx.get("date"))[:10])
        date = str(d0 if t - dt.timedelta(days=400) <= d0 <= t + dt.timedelta(days=1) else t)  # misread years fall back to today
    except ValueError:
        date = str(t)
    tx["name"], tx["note"] = str(tx.get("name") or "")[:80], str(tx.get("note") or "")[:200]
    now = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    note = ("WhatsApp: " + (tx.get("note") or "")).strip(" :")
    doc_id = "wa_" + hashlib.sha1(msg_id.encode()).hexdigest()[:20]  # same WhatsApp message -> same doc, so retries can't double-book
    person = str(tx.get("person") or "").strip()[:60]
    # Money to/from a person you have an open debt with = a repayment, not an expense/income.
    debt = match_debt(debts, person, "i_owe") if tx["kind"] == "expense" else match_debt(debts, person, "owes_me") if tx["kind"] == "income" else None
    if debt or tx["kind"] in ("lend", "borrow"):
        return record_debt(sender, doc_id, tx["kind"], debt, person, amt, acc, date, note, now)
    if tx["kind"] == "expense":
        col, sign = "expenses", -1
        cat = tx.get("category") if tx.get("category") in CATS else "other"
        fields = {"name": tx.get("name") or "Expense", "amount": amt, "date": date, "accountId": acc["id"], "category": cat,
                  "customCategoryName": "", "note": note, "tags": ["whatsapp"], "isRecurring": False, "frequency": "monthly", "createdAt": now}
    else:
        col, sign = "credits", 1
        cat = tx.get("category") if tx.get("category") in INCOME_CATS else "other"
        fields = {"source": tx.get("name") or "Income", "amount": amt, "date": date, "accountId": acc["id"], "note": note, "tags": ["whatsapp"],
                  "isRecurring": False, "frequency": "monthly", "incomeCategory": cat, "accountName": acc.get("name", ""), "createdAt": now}
    if not commit_once([{"update": {"name": f"{DOCS}/ak_vault_{col}/{doc_id}", "fields": {k: enc(v) for k, v in fields.items()}},
                         "currentDocument": {"exists": False}}, balance_write(acc["id"], sign * amt)]):
        return None  # duplicate delivery, already answered
    remember(sender, col, doc_id)
    new_bal = acc["balance"] = float(acc.get("balance") or 0) + sign * amt  # next item of the same screenshot sees it
    icon = "🔴" if sign < 0 else "🟢"
    warn = "\n⚠️ Balance is now negative." if new_bal < 0 else ""
    if sign < 0:
        try: warn += budget_note(cat)
        except Exception as e: print("budget check failed:", repr(e), flush=True)
    return (f"{icon} *{'Expense' if sign < 0 else 'Income'} saved*\n{fields.get('name') or fields.get('source')} · {CURRENCY} {amt:,.0f}\n"
            f"📂 {cat} · 🏦 {acc.get('name')} · 📅 {date}\n💰 {acc.get('name')} balance: {CURRENCY} {new_bal:,.0f}{warn}\n_Reply *undo* to remove._")


def record_debt(sender, doc_id, kind, debt, person, amt, acc, date, note, now):
    if kind in ("lend", "borrow"):
        if not person: return "🤝 Who was it? e.g. *lent 5000 to Bilal*."
        dtype, delta = ("owes_me", -amt) if kind == "lend" else ("i_owe", amt)  # lending: money leaves your account
        fields = {"person": person, "amount": amt, "principal": amt, "type": dtype, "note": note, "dueDate": "", "accountId": acc["id"], "createdAt": now}
        create = {"update": {"name": f"{DOCS}/ak_vault_debts/{doc_id}", "fields": {k: enc(v) for k, v in fields.items()}}, "currentDocument": {"exists": False}}
        if not commit_once([create, balance_write(acc["id"], delta)]): return None
        remember(sender, "debts", doc_id)
        return (f"🤝 *{'Lent to' if kind == 'lend' else 'Borrowed from'} {person}* · {CURRENCY} {amt:,.0f}\n🏦 {acc.get('name')} {'−' if delta < 0 else '+'}{CURRENCY} {amt:,.0f}\n"
                f"_Shows under Debts. Reply *undo* to remove._")
    pay = min(amt, float(debt.get("amount") or 0))
    left = float(debt.get("amount") or 0) - pay
    delta = -pay if debt["type"] == "i_owe" else pay
    dfields = {"amount": enc(left), **({"settled": enc(True), "settledAt": enc(now)} if left <= 0 else {})}
    writes = [{"update": {"name": f"{DOCS}/ak_vault_debtpayments/{doc_id}", "fields": {k: enc(v) for k, v in {
                  "debtId": debt["id"], "person": debt.get("person", ""), "amount": pay, "date": date, "accountId": acc["id"], "accountDelta": delta, "note": note, "createdAt": now}.items()}},
               "currentDocument": {"exists": False}},
              {"update": {"name": f"{DOCS}/ak_vault_debts/{debt['id']}", "fields": dfields}, "updateMask": {"fieldPaths": list(dfields)},
               **({"currentDocument": {"updateTime": debt["_ut"]}} if debt.get("_ut") else {})},  # fails if the debt changed meanwhile
              balance_write(acc["id"], delta)]
    if not commit_once(writes): return None
    remember(sender, "debtpayments", doc_id)
    extra = f"\n➕ {CURRENCY} {amt - pay:,.0f} was more than the debt and was not recorded." if amt > pay else ""
    return (f"🤝 *{'Paid' if debt['type'] == 'i_owe' else 'Received from'} {debt.get('person')}* · {CURRENCY} {pay:,.0f}\n"
            f"{'✅ Fully settled!' if left <= 0 else f'Still {CURRENCY} {left:,.0f} left'} · 🏦 {acc.get('name')}{extra}\n_Reply *undo* to remove._")


def remember(sender, col, doc_id):
    """Last entry per sender, kept in Firestore so undo survives restarts/serverless."""
    try:
        fs_commit([{"update": {"name": f"{DOCS}/ak_vault_botstate/{sender}", "fields": {"col": enc(col), "id": enc(doc_id)}}}])
    except Exception as e:
        print("remember failed:", repr(e), flush=True)


def recall(sender):
    try:
        f = http("GET", f"{FS}/ak_vault_botstate/{sender}?key={FB_KEY}", headers=auth()).get("fields", {})
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise
    return (dec(f["col"]), dec(f["id"])) if "col" in f and "id" in f else None


def commit_once(writes):
    """Commit; False if this exact message was already saved (webhook retry)."""
    try:
        fs_commit(writes); return True
    except urllib.error.HTTPError as e:
        if e.code in (409, 400) and b"ALREADY_EXISTS" in e.read(): return False
        raise


SET_RE = re.compile(r"^\s*(set|update|bal(ance)?s?)\b[\s:,-]*", re.I)


def pair_leftover(text, pairs):
    rest = SET_RE.sub("", text)
    for a, _ in pairs: rest = re.sub(rf"(?<!\w){re.escape(str(a.get('name', '')))}\s*[:=-]?\s*(?:rs\.?|pkr)?\s*-?\d[\d,.]*\s*(?:k|lac|lakh|crore|cr)?", " ", rest, count=1, flags=re.I)
    return re.sub(r"\b(and|aur|now|has|have|is|in|mein|me|hai|hain|rs|pkr|balance|balances)\b", " ", rest, flags=re.I)


QUESTION_RE = re.compile(r"\?|\b(what|how|when|which|who|show|tell|kitna|kitne|kitni|kya|kab|kis|batao|dikhao|statement|report|summary)\b", re.I)


def parse_balances(text, accounts):
    """'set HBL 150000, Meezan: 40,000 JazzCash 3k' -> [(account, 150000.0), ...] for known account names."""
    out, rest = [], SET_RE.sub("", text)
    for a in sorted(accounts, key=lambda a: -len(str(a.get("name", "")))):  # longest names first ("HBL Savings" before "HBL")
        m = re.search(rf"(?<!\w){re.escape(str(a.get('name', '')))}\s*(?:[:=]|-(?=\s))?\s*(?:rs\.?|pkr)?\s*(-?\d[\d,]*(?:\.\d+)?)\s*(k|lac|lakh|crore|cr)?\b", rest, re.I)
        if a.get("name") and m:
            n = to_amount(m.group(0)[m.start(1) - m.start():])
            out.append((a, n)); rest = rest[:m.start()] + " " + rest[m.end():]
    return out


def apply_balances(sender, pairs):
    if not pairs: return None
    writes = [{"update": {"name": f"{DOCS}/ak_vault_accounts/{a['id']}", "fields": {"balance": enc(n)}}, "updateMask": {"fieldPaths": ["balance"]}} for a, n in pairs]
    fs_commit(writes)
    remember(sender, "balances", json.dumps({a["id"]: float(a.get("balance") or 0) - n for a, n in pairs}))  # undo = add these back
    lines = "\n".join(f"• {a.get('name')}: {CURRENCY} {float(a.get('balance') or 0):,.0f} → *{CURRENCY} {n:,.0f}*" for a, n in pairs)
    return f"🏦 *Balances updated*\n{lines}\n_Reply *jin undo* to put them back._"


def command(sender, cmd):
    if cmd in ("help", "hi", "menu", "start"):
        return ("🤖 *AK Vault bot*\nSend: *1500 petrol HBL*, *+80000 salary Meezan*, *lent 5000 to Bilal*, *5000 HBL to JazzCash*, a payment screenshot, a receipt PDF or a voice note.\n"
                "Paying someone you owe, or getting paid back, is matched to their debt automatically.\n"
                "Start every message with *jin*. Set balances: *jin set HBL 150000, Meezan 40000*.\n"
                "Commands: *jin balance* · *jin today* · *jin month* · *jin debts* · *jin bills* · *jin undo*\n"
                "Or just ask: *jin how much did I spend on food this week?* · *jin open a NayaPay account* · *jin remember Ammi's loan is interest free*")
    if cmd == "balance":
        accs = fs_list("accounts")
        return "🏦 *Balances*\n" + "\n".join(f"• {a.get('name')}: {CURRENCY} {float(a.get('balance') or 0):,.0f}" for a in accs) + \
               f"\n*Total: {CURRENCY} {sum(float(a.get('balance') or 0) for a in accs):,.0f}*"
    if cmd == "month":
        m = dt.datetime.now(TZ).strftime("%Y-%m")
        ex = fs_since("expenses", m + "-01")
        inc = sum(float(c.get("amount") or 0) for c in fs_since("credits", m + "-01"))
        by = {}
        for e in ex: by[e.get("category", "other")] = by.get(e.get("category", "other"), 0) + float(e.get("amount") or 0)
        spent = sum(by.values())
        lines = "\n".join(f"• {c}: {CURRENCY} {v:,.0f}" for c, v in sorted(by.items(), key=lambda x: -x[1]))
        return f"📊 *{m}*\nIncome: {CURRENCY} {inc:,.0f}\nSpent: {CURRENCY} {spent:,.0f}\nNet: {CURRENCY} {inc - spent:,.0f}\n{lines}"
    if cmd in ("debts", "owe"):
        ds = [x for x in fs_list("debts") if not x.get("settled") and float(x.get("amount") or 0) > 0]
        if not ds: return "🤝 No open debts."
        mine = sum(float(x.get("amount") or 0) for x in ds if x.get("type") == "owes_me")
        lines = "\n".join(f"• {x.get('person')}: {CURRENCY} {float(x.get('amount') or 0):,.0f} {'owes you' if x.get('type') == 'owes_me' else 'you owe'}" for x in ds)
        return f"🤝 *Debts*\nOwed to you: {CURRENCY} {mine:,.0f}\nYou owe: {CURRENCY} {sum(float(x.get('amount') or 0) for x in ds) - mine:,.0f}\n{lines}"
    if cmd == "statement": cmd = "month"
    if cmd == "bills":
        rows, now = due_rows(7)
        if not rows: return "✅ Nothing due in the next 7 days."
        return "📅 *Next 7 days*\n" + "\n".join(f"• {d}{' ⚠️' if d < now else ''} {n}: {CURRENCY} {a:,.0f}" for d, n, a in rows)
    if cmd == "today":
        t = str(dt.datetime.now(TZ).date())
        ex = [e for e in fs_since("expenses", t) if e.get("date") == t]
        if not ex: return "🌤️ Nothing spent today."
        return f"🧾 *Today · {CURRENCY} {sum(float(e.get('amount') or 0) for e in ex):,.0f}*\n" + "\n".join(
            f"• {e.get('name')}: {CURRENCY} {float(e.get('amount') or 0):,.0f}" for e in sorted(ex, key=lambda e: -float(e.get("amount") or 0))[:15])
    if cmd == "undo":
        st = recall(sender)
        if not st: return "Nothing to undo."
        col, doc_id = st
        forget = {"delete": f"{DOCS}/ak_vault_botstate/{sender}"}
        if col == "balances":  # undo the last "set" by its difference, so app entries made since are kept
            fs_commit([balance_write(k, v) for k, v in json.loads(doc_id).items() if v] + [forget])
            return "↩️ Balances put back to what they were."
        try:  # reverse what the doc says NOW (it may have been edited or deleted in the app)
            cur = http("GET", f"{FS}/ak_vault_{col}/{doc_id}?key={FB_KEY}", headers=auth())
        except urllib.error.HTTPError as e:
            if e.code == 404: fs_commit([forget]); return "Already removed in the app."
            raise
        f = {k: dec(v) for k, v in cur.get("fields", {}).items()}
        writes = [{"delete": cur["name"], "currentDocument": {"updateTime": cur["updateTime"]}}, forget]
        a = float(f.get("amount") or 0)
        back = {"expenses": a, "credits": -a, "debts": (lambda p: p if f.get("type") == "owes_me" else -p)(float(f.get("principal") or a)), "debtpayments": -float(f.get("accountDelta") or 0), "accounts": 0, "transfers": 0}[col]
        if col == "debtpayments" and f.get("debtId"):  # put the amount back on the debt and reopen it
            writes.append({"transform": {"document": f"{DOCS}/ak_vault_debts/{f['debtId']}", "fieldTransforms": [{"fieldPath": "amount", "increment": {"doubleValue": a}}]}})
            writes.append({"update": {"name": f"{DOCS}/ak_vault_debts/{f['debtId']}", "fields": {"settled": enc(False)}}, "updateMask": {"fieldPaths": ["settled"]}})
        if col == "transfers":
            writes += [balance_write(f["from"], a), balance_write(f["to"], -a)]
        if f.get("accountId") and back:
            writes.append(balance_write(f["accountId"], back))
        fs_commit(writes)
        return "↩️ Removed the last entry and restored the balance."
    return None


# ---------- assistant: questions, account changes, memory ----------
ASK = """You are the WhatsApp assistant inside AK Vault, the user's personal finance app. Today is {today}. Currency: {cur}.
Answer from the DATA only; never invent numbers. Be short and friendly (WhatsApp, *bold* allowed, under 900 chars); match the user's language (English/Urdu/Roman Urdu).
You can change things by adding actions. Allowed actions:
{{"type":"create_account","name":str,"account_type":"bank"|"wallet"|"cash"|"saving"|"credit","balance":number}}
{{"type":"rename_account","account":exact current name,"name":new name}}
{{"type":"set_balance","account":exact name,"balance":number}}
{{"type":"remember","note":fact the user wants you to keep}}  {{"type":"forget","note":exact note to drop}}
Bank/wallet names: NayaPay, SadaPay, JazzCash, Easypaisa, Raast = wallet; HBL, Meezan, UBL, MCB, Alfalah, Allied = bank.
Only add an action when the user clearly asks for it. To delete an account or anything else not listed, say to do it in the app.
New expenses/income are recorded elsewhere: if they describe one, tell them to send it like *jin 1500 petrol HBL*.
Return ONLY JSON: {{"reply":str,"actions":[...]}}
NOTES the user taught you: {notes}
DATA: {data}
RECENT CHAT: {hist}
USER: {text}"""


def chat_state(sender):
    try:
        f = http("GET", f"{FS}/ak_vault_botstate/chat_{sender}?key={FB_KEY}", headers=auth()).get("fields", {})
        return json.loads(dec(f.get("h", {"stringValue": "[]"}))), json.loads(dec(f.get("notes", {"stringValue": "[]"}))), True
    except urllib.error.HTTPError as e:
        if e.code == 404: return [], [], True
        print("chat read failed:", repr(e), flush=True)
    except Exception as e:
        print("chat read failed:", repr(e), flush=True)
    return [], [], False  # don't save over notes we couldn't read


def left():
    """Seconds left of the 60s Vercel run (handle() starts the clock); 50 keeps room to reply."""
    return 50 - (time.monotonic() - _clock[0])


_clock = [time.monotonic()]


def gemini_json(parts, temp=0.2):
    if isinstance(parts, str): parts = [{"text": parts}]
    body = {"contents": [{"parts": parts}], "generationConfig": {"responseMimeType": "application/json", "temperature": temp}}
    err = None
    for m in MODELS:  # next model on quota/overload errors, while time allows
        if left() < 8: break
        try:
            r = http("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", body, {"x-goog-api-key": GEMINI_KEY}, timeout=min(20, left() - 4))
            return json.loads(r["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as e:
            err = e
    raise err or TimeoutError("no time left")


def vault_data(accounts, debts):
    since = (dt.datetime.now(TZ).date().replace(day=1) - dt.timedelta(days=1)).replace(day=1)  # this + last month
    names = {a["id"]: a.get("name") for a in accounts}
    row = lambda e, k: {"date": e.get("date"), "what": e.get("name") or e.get("source"), "amount": float(e.get("amount") or 0),
                        "category": e.get("category"), "account": names.get(e.get("accountId"), ""), "kind": k}
    tx = sorted([row(e, "expense") for e in fs_since("expenses", str(since), False)] + [row(c, "income") for c in fs_since("credits", str(since), False)],
                key=lambda r: str(r["date"]), reverse=True)[:400]  # ponytail: 2 months, 400 rows; add a date-range query when older statements are asked for
    bills, _ = due_rows(30)
    return json.dumps({"accounts": [{"name": a.get("name"), "type": a.get("type"), "balance": float(a.get("balance") or 0)} for a in accounts],
                       "open_debts": [{"person": x.get("person"), "amount": float(x.get("amount") or 0), "due": x.get("dueDate") or "",
                                       "direction": "owes the user" if x.get("type") == "owes_me" else "user owes"} for x in debts],
                       "budgets": [{"category": b.get("category"), "limit": b.get("limit")} for b in fs_list("budgets")],
                       "bills_next_30_days": [{"date": d, "what": n, "amount": a} for d, n, a in bills], "transactions": tx}, default=str)


ACTION_RE = re.compile(r"\b(open|new|create|add|make|rename|change|call it|set|update|correct|remember|forget|yaad|bhool|khol|kholo|bana|banao|naya|nayi|naam)\b", re.I)


def do_actions(sender, acts, accounts):
    by, done, notes_add, notes_drop, pairs = {str(a.get("name", "")).lower(): a for a in accounts}, [], [], [], []
    for x in acts if isinstance(acts, list) else []:
        t, name = x.get("type"), str(x.get("name") or "").strip()[:40]
        if t == "create_account" and name:
            if name.lower() in by: done.append(f"ℹ️ {name} already exists"); continue
            kind = x.get("account_type") if x.get("account_type") in ("bank", "wallet", "cash", "saving", "credit") else "bank"
            doc_id = "wa_" + hashlib.sha1(f"{sender}{name.lower()}{time.time()}".encode()).hexdigest()[:16]
            fs_commit([{"update": {"name": f"{DOCS}/ak_vault_accounts/{doc_id}", "fields": {k: enc(v) for k, v in {
                "name": name, "type": kind, "balance": to_amount(x.get("balance")), "color": "#14b8a6", "createdAt": dt.datetime.now(dt.timezone.utc).isoformat()}.items()}},
                "currentDocument": {"exists": False}}])
            remember(sender, "accounts", doc_id); by[name.lower()] = {"id": doc_id, "name": name}
            done.append(f"✅ Opened *{name}* ({kind}) · {CURRENCY} {to_amount(x.get('balance')):,.0f}")
        elif t == "rename_account" and name and str(x.get("account", "")).lower() in by:
            a = by[str(x["account"]).lower()]
            fs_commit([{"update": {"name": f"{DOCS}/ak_vault_accounts/{a['id']}", "fields": {"name": enc(name)}}, "updateMask": {"fieldPaths": ["name"]}}])
            done.append(f"✏️ Renamed {a.get('name')} → *{name}*")
        elif t == "set_balance" and str(x.get("account", "")).lower() in by and x.get("balance") not in (None, ""):
            pairs.append((by[str(x["account"]).lower()], to_amount(x.get("balance"))))
        elif t == "remember" and x.get("note"): notes_add.append(str(x["note"])[:200])
        elif t == "forget" and x.get("note"): notes_drop.append(str(x["note"]))
    if pairs: done.append(apply_balances(sender, pairs))  # one call, so one undo puts them all back
    return done, notes_add, notes_drop


def assistant(sender, text, accounts, debts):
    hist, notes, ok = chat_state(sender)
    out = gemini_json(ASK.format(today=dt.datetime.now(TZ).strftime("%A %Y-%m-%d"), cur=CURRENCY, notes=notes or "none",
                                 data=vault_data(accounts, debts), hist=json.dumps(hist[-8:]), text=text))
    # Actions only when the user's own words ask for one: DATA (merchant names from screenshots) can't trigger changes.
    done, add, drop = do_actions(sender, out.get("actions"), accounts) if ACTION_RE.search(text) else ([], [], [])
    notes = [n for n in notes if n not in drop] + add
    msg = "\n".join([str(out.get("reply") or "").strip()] + done).strip() or "🤔 Not sure. Try *jin help*."
    hist = (hist + [["user", text[:300]], ["bot", msg[:300]]])[-12:]
    try:
        if not ok: return msg
        fs_commit([{"update": {"name": f"{DOCS}/ak_vault_botstate/chat_{sender}", "fields": {"h": enc(json.dumps(hist)), "notes": enc(json.dumps(notes[-30:]))}}}])
    except Exception as e:
        print("chat save failed:", repr(e), flush=True)
    return msg


GUESS = (("debts", ("owe", "udhaar", "udhar", "debt", "lena", "dena")), ("today", ("today", "aaj")), ("balance", ("balance", "how much money", "kitne paise")),
         ("month", ("statement", "month", "mahina", "this month")), ("bills", ("bill", "due")), ("help", ("help", "what can you")))


def guess_command(text):
    """No-AI fallback: map a plain question to a command."""
    low = text.lower()
    if re.search(r"\d", low) and not re.search(r"\?|what|how|kitn", low): return None  # looks like an entry, not a question
    return next((c for c, ks in GUESS if any(k in low for k in ks)), None)


def reply(number, text):
    http("POST", f"{AKWA_URL}/api/v1/message/{AKWA_INSTANCE}/text", {"number": number, "text": text}, {"apikey": AKWA_KEY})


def say(to, text):
    """Reply after the entry is saved: a failed reply must not claim the save failed."""
    try: reply(to, text)
    except Exception as e: print("reply failed:", repr(e), flush=True)


def handle(ev):
    _clock[0] = time.monotonic()
    d = ev.get("data") or {}
    if ev.get("event") != "messages.upsert" or d.get("fromMe") or d.get("isGroup"):
        return
    if ev.get("instance") != AKWA_INSTANCE:
        print(f"ignored: instance {ev.get('instance')!r} is not AKWA_INSTANCE {AKWA_INSTANCE!r}", flush=True); return
    with _seen_lock:  # Render cold starts make AK WA retry; answer each message once
        if d.get("id") in _seen: return
        now_ = time.time()
        for k in [k for k, v in _seen.items() if now_ - v > 3600]: del _seen[k]
        if d.get("id"): _seen[d["id"]] = now_
    # WhatsApp may hide the phone behind a LID ("8965...@lid"); match the phone or any of the sender's IDs.
    ids = {re.sub(r"\D", "", str(x).split("@")[0].split(":")[0]) for x in (d.get("chatPhone"), d.get("chat"), d.get("sender"), d.get("senderAlt")) if x} - {""}
    if not ALLOWED or not ids & ALLOWED:
        print("ignored sender (add one of these to ALLOWED_NUMBERS if it's you):", sorted(ids), flush=True)
        return  # fail closed: only the owner's numbers can touch the vault
    sender = d.get("chatPhone") or sorted(ids & ALLOWED)[0]
    to = d.get("chat") or sender  # reply in the same chat; works for hidden @lid chats
    text = (d.get("text") or "").strip()
    voice = d.get("type") == "audio"
    if TRIGGER_RE and not voice:  # voice notes can't carry a caption; the AI checks they say "jin"
        if not TRIGGER_RE.search(text): return  # not for the vault (screenshots need "jin" in the caption)
        text = TRIGGER_RE.sub("", text, count=1).strip(" :,.-")
    # Claim the message once in Firestore: serverless retries land on fresh instances with no memory.
    if d.get("id") and not commit_once([{"update": {"name": f"{DOCS}/ak_vault_botstate/m_{hashlib.sha1(d['id'].encode()).hexdigest()[:20]}",
                                                    "fields": {"at": enc(time.time()), "expireAt": {"timestampValue": dt.datetime.fromtimestamp(time.time() + 86400 * 7, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}}}, "currentDocument": {"exists": False}}]):
        return
    try:
        out = command(sender, text.lower().strip(" ?!.")) if text and not d.get("mediaUrl") else None
        if out is None and SET_RE.match(text) and not d.get("mediaUrl"):
            out = apply_balances(sender, parse_balances(text, fs_list("accounts")))  # None ("set up a NayaPay account", "balance of HBL?") -> assistant
        if out is None:
            media, mime = None, d.get("mimetype") or ""
            if d.get("mediaUrl"):
                if mime.split(";")[0] not in MEDIA_OK:
                    return say(to, "📎 I can read screenshots/photos, PDFs and voice notes. Send one of those, or type it: *1500 petrol HBL*.")
                u = d["mediaUrl"] if d["mediaUrl"].startswith("http") else AKWA_URL + d["mediaUrl"]
                req = urllib.request.Request(u, headers={"User-Agent": "AK-Vault-Bot/1.0", **({"apikey": AKWA_KEY} if u.startswith(AKWA_URL) else {})})  # never leak the key to S3 URLs
                with urllib.request.urlopen(req, timeout=15) as r:
                    media = r.read(MAX_MEDIA + 1)
                if len(media) > MAX_MEDIA:
                    return say(to, "📎 That file is too big (max 15 MB). Send a screenshot instead.")
            if not media and not text:
                return say(to, command(sender, "help"))  # bare "jin"
            accounts = fs_list("accounts")
            debts = [x for x in fs_list("debts") if not x.get("settled")]
            tx = None
            asked = bool(GEMINI_KEY and text and not media and QUESTION_RE.search(text) and not re.search(r"\d", text))  # plain question: skip the extract call
            if GEMINI_KEY and not asked:
                try:
                    tx = ai_extract(text, media, mime, accounts, sorted({str(x.get("person")) for x in debts}))
                except Exception as e:
                    print("ai failed:", repr(e), flush=True)
            items = tx if isinstance(tx, list) else [tx]  # a screenshot can hold several payments
            items = [x for x in items if isinstance(x, dict)]
            if text and not media and items and all(x.get("kind") in ("ask", "ignore") for x in items) or asked:
                try: return say(to, assistant(sender, text, accounts, debts))
                except Exception as e:
                    print("assistant failed:", repr(e), flush=True)
                    return say(to, command(sender, guess_command(text) or "help"))
            if not items:  # AI off or failed: plain-text fallback.
                g = guess_command(text) if not media else None
                if g: return say(to, command(sender, g))
                pairs = parse_balances(text, accounts) if not media else []
                if len(pairs) >= 2 and not re.search(r"[^\W\d_]{3,}", pair_leftover(text, pairs)):  # only "HBL 150000, Meezan 3000", not "paid HBL 5000 for rent"
                    return say(to, apply_balances(sender, pairs))
                items = [quick_parse(text) or {}]
            sb = [x for x in items if x.get("kind") == "set_balances"] if not media else []  # a forwarded document can't rewrite balances
            items = [x for x in items if x.get("kind") not in ("set_balances", "ignore")] or ([] if mime.startswith("audio") else [{}])  # voice without "jin": stay quiet
            if sb:
                by = {str(a.get("name", "")).lower(): a for a in accounts}
                pairs = [(by[str(b.get("account", "")).lower()], to_amount(b.get("balance"))) for x in sb for b in x.get("balances") or []
                         if str(b.get("account", "")).lower() in by and b.get("balance") not in (None, "")]
                out = apply_balances(sender, pairs) or "🏦 I couldn't match those accounts. Yours are: " + ", ".join(by)
                if out: say(to, out)
                return
            base = d.get("id") or str(time.time())
            res = []
            for i, x in enumerate(items[:10]):  # each item on its own: one failure must not hide (and invite re-sending) the saved ones
                try: res.append(record(sender, base if i == 0 else f"{base}_{i}", x, accounts, text, debts))
                except Exception as e:
                    print("record failed:", repr(e), flush=True)
                    res.append(f"⚠️ Item {i + 1} ({x.get('name') or 'entry'}) couldn't be saved. Send just that one again." if len(items) > 1 else None)
                    if len(items) == 1: raise
            out = "\n\n".join(filter(None, res))
        if out: say(to, out)
    except Exception as e:
        print("error:", repr(e), flush=True)
        try: reply(to, f"⚠️ Couldn't save that ({type(e).__name__}). Try again or type it like *1500 petrol HBL*.")
        except Exception: pass


def nightly_report():
    t, m = str(dt.datetime.now(TZ).date()), dt.datetime.now(TZ).strftime("%Y-%m")
    ex = fs_since("expenses", m + "-01")
    today = sum(float(e.get("amount") or 0) for e in ex if e.get("date") == t)
    rows, now = due_rows(1)
    lines = [f"🌙 *AK Vault · {t}*", f"Spent today: {CURRENCY} {today:,.0f}", f"This month: {CURRENCY} {sum(float(e.get('amount') or 0) for e in ex):,.0f}"]
    if rows: lines += ["", "📅 *Due by tomorrow*"] + [f"• {d}{' ⚠️ overdue' if d < now else ''} {n}: {CURRENCY} {a:,.0f}" for d, n, a in rows]
    return "\n".join(lines)


class Hook(BaseHTTPRequestHandler):
    def do_GET(self):
        if urllib.parse.urlsplit(self.path).path.rstrip("/") in ("/cron", "/api/cron"):  # Vercel Cron sends "Authorization: Bearer $CRON_SECRET"
            sec = E("CRON_SECRET", "")  # optional: without it, only Vercel's cron agent is accepted (worst case: you get your own report)
            ok = hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + sec) if sec else self.headers.get("User-Agent", "").startswith("vercel-cron")
            if not ok:
                self.send_response(401); self.end_headers(); return
            to = E("REPORT_TO") or next((n for n in sorted(ALLOWED) if n.startswith("92") and len(n) == 12), "")
            try:
                if to: reply(to, nightly_report())
                else: print("nightly report: no recipient, set REPORT_TO", flush=True)
            except Exception as e:
                print("report failed:", repr(e), flush=True)
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= 1_000_000:
            self.send_response(413); self.end_headers(); return
        body = self.rfile.read(n)
        ts = self.headers.get("X-AKWA-Timestamp", "")
        want = "sha256=" + hmac.new(SECRET.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        if not SECRET or not hmac.compare_digest(want, self.headers.get("X-AKWA-Signature", "")) or not ts.isdigit() or abs(time.time() - int(ts)) > 600:
            self.send_response(401); self.end_headers(); return
        if SYNC:  # serverless (Vercel): work must finish before the response; retries can't double-book
            handle(json.loads(body)); self.send_response(200); self.end_headers(); return
        self.send_response(200); self.end_headers()  # ack fast; AK WA retries otherwise
        threading.Thread(target=handle, args=(json.loads(body),), daemon=True).start()

    def log_message(self, *a): pass


if __name__ == "__main__":
    port = int(E("PORT", "8080"))  # Render sets PORT
    print(f"AK Vault bot listening on :{port}", flush=True)
    ThreadingHTTPServer(("", port), Hook).serve_forever()
