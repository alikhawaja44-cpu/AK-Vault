"""AK Vault WhatsApp bot: AK WA webhook -> Gemini -> Firestore entry -> WhatsApp reply.

Send the bot number a text ("paid 1500 for petrol from HBL"), a payment
screenshot, a PDF receipt or a voice note. It records the expense/income in
AK Vault and adjusts the account balance, exactly like the app does.
Commands: help, balance, month, undo.  Stdlib only.
"""
import base64, datetime as dt, difflib, hashlib, hmac, json, os, re, threading, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

E = os.environ.get
PROJECT = E("FIREBASE_PROJECT", "ak-vault")
FB_KEY = E("FIREBASE_WEB_KEY", "AIzaSyADUKedyHbXz5QaIzgRDNbVTggAf0-RxKg")  # ak-vault web key (public by design; access is guarded by login + rules)
AKWA_URL = E("AKWA_URL", "http://ak-wa:8080").rstrip("/")
AKWA_KEY = E("AKWA_API_KEY", "")
AKWA_INSTANCE = E("AKWA_INSTANCE", "vault")
SECRET = E("WEBHOOK_SECRET", "")
ALLOWED = {re.sub(r"\D", "", n) for n in E("ALLOWED_NUMBERS", "").split(",") if n.strip()}
GEMINI_KEY = E("GEMINI_API_KEY", "")
MODELS = [m.strip() for m in E("GEMINI_MODELS", "gemini-flash-latest,gemini-flash-lite-latest").split(",") if m.strip()]
BOT_EMAIL, BOT_PASSWORD = E("BOT_EMAIL", "vault-bot@aknubes.com"), E("BOT_PASSWORD", "")  # Firebase user for the bot (needed once rules are locked)
DEFAULT_ACCOUNT = E("DEFAULT_ACCOUNT", "")  # account name used when the message names none
CURRENCY = E("CURRENCY", "Rs")
OWNER = E("OWNER_NAME", "Muhammad Ali Khawaja")  # sender AND receiver on a screenshot = own transfer
BASE = E("BASE_CURRENCY", "PKR").upper()  # app's currency; accounts may hold others (JPY cash, USDT on Binance)
CRYPTO = {"USDT": "tether", "USDC": "usd-coin", "BTC": "bitcoin", "ETH": "ethereum", "BNB": "binancecoin", "SOL": "solana", "XRP": "ripple", "DOGE": "dogecoin",
          "TRX": "tron", "TON": "the-open-network", "ADA": "cardano", "LTC": "litecoin", "PEPE": "pepe", "SHIB": "shiba-inu", "XAU": "tether-gold"}  # same list as the app
SYMBOLS = {"PKR": CURRENCY, "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "CN¥", "INR": "₹", "TRY": "₺", "THB": "฿"}
SYNC = bool(E("VERCEL"))
TRIGGER = E("TRIGGER", "jin").strip()  # only messages containing this word are handled ("" = all)
TRIGGER_RE = re.compile(rf"\b{re.escape(TRIGGER)}\b", re.I) if TRIGGER else None  # Vercel sets VERCEL=1
try: TZ = ZoneInfo(E("BOT_TZ", "Asia/Karachi"))  # not "TZ": Vercel/AWS set TZ=":UTC", which ZoneInfo rejects
except Exception: print("bad BOT_TZ, using Asia/Karachi", flush=True); TZ = ZoneInfo("Asia/Karachi")

DOCS = f"projects/{PROJECT}/databases/(default)/documents"
FS = f"https://firestore.googleapis.com/v1/{DOCS}"
CATS = ["food", "fuel", "bills", "shopping", "entertainment", "health", "education", "travel", "groceries", "kids", "household", "personal", "other"]
FOR = ["home", "kids", "me", "wife", "family", "other"]  # expense profile, same as the app
FOR_OF = {"kids": "kids", "household": "home", "groceries": "home", "bills": "home", "fuel": "me", "personal": "me"}
INCOME_CATS = ["salary", "freelance", "business", "rental", "gift", "investment", "other"]
MAX_AMOUNT = float(E("MAX_AMOUNT", "5000000"))  # sanity cap per entry
MEDIA_OK = ("image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic", "application/pdf", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/wav")
MAX_MEDIA = 15_000_000  # Gemini inline limit is ~20 MB
_seen, _seen_lock = {}, threading.Lock()  # message ids already handled (cold-start duplicates)


def http(method, url, body=None, headers=None, raw=False, timeout=12):
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    # Cloudflare (in front of wa.aknubes.com) blocks the default "Python-urllib" agent with 403.
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", "User-Agent": "AK-Vault-Bot/1.0", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = r.read()
    except urllib.error.HTTPError as e:
        body_ = e.read(); e.read = lambda *a: body_  # keep the body readable for callers (ALREADY_EXISTS checks)
        print(f"HTTP {e.code} from {re.sub(r'[0-9]{4,}(?=[0-9]{3})', '***', url.split('?')[0])}: {body_[:300]!r}", flush=True)
        raise
    return out if raw else json.loads(out or b"{}")


# ---------- Firestore REST (typed values) ----------
_tok = {"id": "", "exp": 0}
_tok_lock = threading.Lock()


def auth():
    """Bearer header for the bot's Firebase user; empty when no login is configured."""
    if not (BOT_EMAIL and BOT_PASSWORD): return {}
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
    docs = [x for x in docs if (not month_only or str(x.get("date", ""))[:7] == date[:7]) and str(x.get("date", "")) <= today]
    curs = acc_currencies() if docs else {}
    for x in docs:  # entries on foreign-currency accounts: totals are in BASE
        c = curs.get(x.get("accountId"), BASE)
        if c != BASE: x["native"], x["cur"], x["amount"] = x.get("amount"), c, float(x.get("amount") or 0) * (per_unit(c) or 1)
    return docs


_rates = {}


def per_unit(code):
    """Value of 1 `code` in BASE (live, cached 1h); None if unknown."""
    c = str(code or BASE).upper()
    if c == BASE: return 1.0
    if not _rates or time.time() - _rates.get("at", 0) > 3600:
        try:
            fx = http("GET", f"https://open.er-api.com/v6/latest/{BASE}", timeout=6)["rates"]
            cg = http("GET", "https://api.coingecko.com/api/v3/simple/price?ids=" + ",".join(CRYPTO.values()) + f"&vs_currencies={BASE.lower()}", timeout=6)
            _rates.update(fx=fx, crypto={k: v.get(BASE.lower()) for k, v in cg.items()}, at=time.time())
        except Exception as e:
            print("rates failed:", repr(e), flush=True)
            if not _rates: return None
    v = _rates.get("crypto", {}).get(CRYPTO[c]) if c in CRYPTO else (1 / _rates["fx"][c] if _rates.get("fx", {}).get(c) else None)
    return v


def convert(amount, frm, to):
    a, b = per_unit(frm), per_unit(to)
    return amount * a / b if a and b else None


def known(c): return c == BASE or c in CRYPTO or per_unit(c) is not None


def cur(a): return str((a or {}).get("currency") or BASE).upper()


def money(n, code=BASE):
    code, n = str(code or BASE).upper(), float(n or 0)
    s = SYMBOLS.get(code, code)
    return f"{s} {n:,.{0 if abs(n) >= 100 or n == int(n) else 2}f}" if code not in CRYPTO else f"{n:,.8f}".rstrip("0").rstrip(".") + f" {code}"


_accs = [0.0, []]


def acc_currencies():
    if time.time() - _accs[0] > 20: _accs[:] = [time.time(), fs_list("accounts")]
    return {a["id"]: cur(a) for a in _accs[1]}


def monthly_note(name, date):
    """Spotted in 2+ earlier months and not a recurring rule yet -> suggest tracking it."""
    n = str(name).strip().lower()
    past = [e for e in history() if not e.get("income") and str(e.get("name", "")).strip().lower() == n and str(e.get("date", ""))[:7] < date[:7]]
    if len({str(e.get("date"))[:7] for e in past}) < 2 or any(str(r.get("name", "")).strip().lower() == n for r in fs_list("recurring")): return ""
    day = round(sum(int(str(e["date"])[8:10]) for e in past) / len(past))
    return f"\n🔁 You pay *{name}* every month (~{day}th). Say *jin make {name} monthly* and I'll track it."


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
Moving money between the user's OWN accounts listed above (e.g. "5000 HBL to JazzCash", "moved 10k from Meezan to cash") is a transfer; money to or from a PERSON
(paid/returned/gave 5k to Biya from Home Cash) is not a transfer: it is expense (to them) or income (from them) with "person" set and "account" = the user's account;
paying back what the user owes, or being paid back, is matched to the debt automatically. Test: if BOTH ends are in the Accounts list it is ALWAYS a transfer, never an expense, however it is worded (only exception: paying a credit card bill or loan instalment = expense, category bills).
Money that has NOT moved yet ("will transfer tomorrow", "planning to", "don't") is kind "ask", never a transaction.
A screenshot where sender and receiver are both the user ({owner}) is a transfer too. Cash withdrawn from a bank/ATM = transfer from that bank to the user's cash/wallet account; cash deposited = the reverse. A transfer is
{{"kind":"transfer","amount":number,"currency":"" or ISO code if not {base},"received":number only if a different amount arrived,"from":exact account name,"to":exact account name,"date":"YYYY-MM-DD","note":""}}.
Also give "for" (the profile) for expenses AND income. Existing profiles: {fors}. Prefer one of them; if the entry clearly belongs to a new
group that will repeat (e.g. car, bike, business, office, mother, rent property, committee), invent a short lowercase name (1-2 words) and it becomes a new profile.
Defaults: kids = diapers/Pampers, baby milk/formula, toys, school fees, kids' clothes (category kids, NOT shopping);
home = groceries, rent, utilities, maid, household items; me = petrol, bike, mobile, my clothes, my salary; wife = her clothes, salon, her things; family = parents/relatives.
Learned from this user's past entries (follow them; "name→category/for"): {learned}
User's rules and facts: {rules}
How this user wrote earlier entries (their style; follow the same reading):
{examples}
The user may call a profile a "category" or "folder" (e.g. "make a V category and put it there, all credit/debit of V go there"): that is "for" (here "v"), for money in AND out.
If the text also gives a standing instruction for future entries, put it in "rule" in plain words with the concrete payee/sender so it can be applied later
(e.g. "Payments from or to Hamza Ali go to profile v"); otherwise "rule":"".
Return ONLY JSON: {{"kind":"expense"|"income"|"lend"|"borrow"|"transfer"|"ask"|"ignore","for":"","rule":"","name":short merchant/description,"amount":number,
"currency":ISO code of the amount if it is clearly not {base} (USD, JPY, USDT…) else "","date":"YYYY-MM-DD","category":one category id,"account":exact account name from the list or "","person":the other PERSON's name if money went to/came from a person (not a shop/company) else "","note":short extra detail}}
Rules: for a payment/transfer screenshot use the final paid amount (not balance); "received/salary/got paid" = income;
LOANS: money given to a person that they will pay back ("loan", "qarz", "udhaar", "he'll return it") = lend, whatever it is for (wedding, hospital…);
money a person gives the user that the user must pay back = borrow. Put the reason in "note" (e.g. "wedding"), the person in "person". a transfer TO a person = expense with person set; money FROM a person = income with person set;
date defaults to today; match the account by bank/wallet named in the message or screenshot (e.g. JazzCash, Easypaisa, HBL, Meezan);
kind "ask" if it is a question, a request (open/rename an account, remember something, a report or statement) or chat rather than a new transaction;
kind "ignore" only if it has nothing to do with money; for a voice note, kind "ignore" unless the speaker says the word "jin"; if the image shows several separate payments return a JSON array of these objects. Message text: {text}"""


def history():
    """Last ~3 months of expenses, once per message (learning + monthly detection)."""
    if _hist[0] != _clock[0]:
        since = (dt.datetime.now(TZ).date().replace(day=1) - dt.timedelta(days=62)).replace(day=1)
        try: _hist[:] = [_clock[0], fs_since("expenses", str(since), False) + [{**c, "name": c.get("source"), "category": c.get("incomeCategory"), "income": True} for c in fs_since("credits", str(since), False)]]
        except Exception as e: print("history failed:", repr(e), flush=True); _hist[:] = [_clock[0], []]
    return _hist[1]


_hist = [None, []]


def profile_key(s):
    k = re.sub(r"\s+", " ", re.sub(r"[^\w ]", "", str(s or "").lower())).strip()[:20]
    return k if k and not k.isdigit() else ""


def profiles():
    """Defaults + every profile already used (newest data), most used first."""
    n = {}
    for e in history(): k = profile_key(e.get("for")); n[k] = n.get(k, 0) + 1 if k else 0
    return FOR + sorted((k for k in n if k and k not in FOR), key=lambda k: -n[k])


def profile_entries(p):
    """Every entry in profile p over ~3 months: money in, money out, net."""
    rows = sorted((e for e in history() if (e.get("for") or ("other" if e.get("income") else FOR_OF.get(e.get("category"), "other"))) == p), key=lambda e: str(e.get("date", "")), reverse=True)
    if not rows: return f"🏷️ *{p.title()}*: no entries in the last 3 months."
    inn = sum(float(e.get("amount") or 0) for e in rows if e.get("income")); out = sum(float(e.get("amount") or 0) for e in rows if not e.get("income"))
    lines = "\n".join(f"{'🟢 +' if e.get('income') else '🔴 −'}{money(e.get('amount'))} · {e.get('name') or 'Entry'} · {str(e.get('date', ''))[5:]}" for e in rows[:25])
    return f"🏷️ *{p.title()} profile* (3 months)\n{lines}" + (f"\n… and {len(rows) - 25} more" if len(rows) > 25 else "") + \
        f"\n\n📥 In: {money(inn)} · 📤 Out: {money(out)}\n*Net: {money(inn - out)}*"


def learned():
    """'pampers→kids/kids; shell→fuel/me' from the newest entry per name: app edits teach the bot (≤40 names to keep prompts small)."""
    seen = {}
    for e in sorted(history(), key=lambda e: str(e.get("date", ""))):
        if e.get("name"): seen[str(e["name"]).strip().lower()[:30]] = f"{e.get('category', 'other')}/{e.get('for') or FOR_OF.get(e.get('category'), 'other')}"
    return "; ".join(f"{k}→{v}" for k, v in list(seen.items())[-40:]) or "none"


def ai_extract(text, media, mime, accounts, people=(), rules=(), examples=()):
    parts = [{"text": PROMPT.format(today=dt.datetime.now(TZ).date(), tz=TZ.key, accounts=[a.get("name") for a in accounts], people=list(people) or "none",
                                    cats=CATS, icats=INCOME_CATS, base=BASE, owner=OWNER, fors=profiles(), examples="\n".join(f"  “{e[0]}” → {e[1]}" for e in list(examples)[-12:]) or "none", learned=learned(), rules=list(rules)[-15:] or "none", text=text or "(none)")}]
    if media: parts.append({"inline_data": {"mime_type": mime.split(";")[0], "data": base64.b64encode(media).decode()}})
    return gemini_json(parts, 0, 512)  # a little thinking: reading money right matters more than half a second


UNIT = r"(?:k|la+(?:c|kh)s?|crores?|cr|thousand|hazaa?r|million|hundred|sau)"
def unit_mult(u):
    u = (u or "").lower()
    return next((v for p, v in (("la", 1e5), ("cr", 1e7), ("mil", 1e6), ("k", 1e3), ("th", 1e3), ("haz", 1e3), ("hun", 100), ("sau", 100)) if u.startswith(p)), 1)


def to_amount(v):
    """1500 | '1,500' | 'Rs. 1,500' | '1.5k' | '2 lakh' | '-500' -> float (0 if none)."""
    if isinstance(v, (int, float)): return float(v)
    m = re.search(rf"(-?\d[\d,]*(?:\.\d+)?)(?:\s*({UNIT})\b)?", str(v or ""), re.I)  # keeps "-": balances can be overdrawn
    return float(m[1].replace(",", "")) * unit_mult(m[2]) if m else 0.0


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


NUM_RE = re.compile(rf"(?<![\w.])(?:(?:rs|pkr)\.?\s*)?(\d[\d,]*(?:\.\d+)?)\s*({UNIT})?(?:\s*(?:rs|pkr|rupees))?\b", re.I)
GENERIC = {"bank", "account", "acc", "limited", "ltd"}
WEAK = {"home", "my", "cash", "wallet", "savings", "saving", "main", "office", "business", "card"}  # too common to stand for an account alone


def numbers(text):
    return [to_amount(m.group(0)) for m in NUM_RE.finditer(text or "")]


def mark_accounts(text, accounts):
    """Replace every mention of the user's accounts by «index» (exact names first, then small typos: 'albaraka', 'Mezan')."""
    toks = [(m.start(), m.end(), m.group(0).lower()) for m in re.finditer(r"[^\W_]+", text or "")]
    names = []
    for i, a in enumerate(accounts):
        ws = re.findall(r"[^\W_]+", str(a.get("name", "")).lower())
        core = [w for w in ws if w not in GENERIC]
        for v in ([ws, core] if core and len("".join(core)) >= 3 and not set(core) <= WEAK else [ws]):
            if v and (v, i) not in names: names.append((v, i))
    names.sort(key=lambda x: -len("".join(x[0])))
    dup = lambda v, i: any(w == v and j != i for w, j in names)  # same short name on two accounts: ambiguous
    used, spans = set(), []
    for fuzzy in (False, True):
        for v, i in names:
            want = "".join(v)
            if dup(v, i) or fuzzy and len(want) < 7: continue
            for n in ((len(v), len(v) + 1, len(v) - 1) if fuzzy else (len(v),)):
                for k in range(len(toks) - n + 1 if n > 0 else 0):
                    if used & set(range(k, k + n)): continue
                    got = "".join(t[2] for t in toks[k:k + n])
                    if got == want or fuzzy and not got.isdigit() and difflib.SequenceMatcher(None, got, want).ratio() >= (.86 if n == len(v) else .93):
                        used |= set(range(k, k + n)); spans.append((toks[k][0], toks[k + n - 1][1], i))
    out, at = "", 0
    for b, e, i in sorted(spans): out += text[at:b] + f"«{i}»"; at = e
    return out + (text or "")[at:]


_F = r"(?:[\s,.:]|\b(?:my|the|own|bank|account|acc|a/c|ac|mera|mere|meri|apne|apna|apni|wala|wale)\b)*"
_G = r"(?:[\s,.:&]|\b(?:my|the|own|bank|account|acc|a/c|ac|nikaa?l|nikal\w*|ke|kar|karke|amount|of|rs|pkr|rupees|rupay|and|then|transfer(?:red)?|move[d]?|shift(?:ed)?|sen[dt]|put|\d[\d,.]*\s*" + UNIT + r"?)\b)*"
OWN_RES = (re.compile(rf"«(\d+)»{_G}(?:\bto\b|\binto\b|\bse\b|->|→|=>|>){_G}«(\d+)»", re.I),
           re.compile(rf"«(\d+)»{_G}(?:\bin\b){_F}«(\d+)»", re.I))
OWN_REV = re.compile(rf"«(\d+)»\s*(?:mein|main|me|ko)\b{_G}«(\d+)»\s*se\b|\b(?:to|into|in){_F}«(\d+)»{_G}\bfrom{_F}«(\d+)»", re.I)
NOT_NOW = re.compile(r"\?|\b(not|don'?t|didn'?t|never|will|tomorrow|should i|can i|if i|plan|planning|remind|undo|cancel(?:led)?|delete|remove|reverse|wrong|gh?alat|mistake|failed|twice|duplicate)\b", re.I)


def own_transfer(text, accounts, amount=0, person=""):
    """Both ends are the user's own accounts ('300000 transfer from Albarak Bank to Habib Metro') -> transfer. Decided by code, never left to the AI."""
    s = mark_accounts(text, accounts)
    if NOT_NOW.search(re.sub(r"\bjin\b|\bnot (?:an? )?(?:expense|income|loan)\b", "", s, flags=re.I)): return None
    m = next((m for m in (r.search(s) for r in OWN_RES) if m), None)
    src, dst = (int(m[1]), int(m[2])) if m else (None, None)
    if not m:
        m = OWN_REV.search(s)
        if not m: return None
        src, dst = int(m[2] or m[4]), int(m[1] or m[3])
    if src == dst or len(re.findall(r"«\d+»", s)) > 2: return None
    if re.match(r"\s*(?!i\b|we\b|maine\b|mene\b|just\b)[^\W\d_]+\s+(?:ne|sent|gave|transferred)\b", s, re.I) or re.match(r"\s+[^\W\d_]+\s+(?:bhai|sahab|sb|baji|uncle)\b", s[m.end():], re.I): return None
    # somebody else's account at that bank: "to JazzCash of Ali", "from Ali's HBL", "HBL to JazzCash for rent" -> let the AI read it
    if re.match(r"\s*(?:'s|of|ka|ki|ke|k)\b\s*(?!mine|me\b|my|acc|a/c|andar)\w", s[m.end():], re.I) or re.search(r"(?:'s|’s)\s*$", s[:m.start()]): return None
    w = re.search(r"\bfrom\s+(\w+)\s*$", s[:m.start()], re.I)
    if w and w[1].lower() not in ("my", "the", "own", "mera", "mere", "apne", "bank", "account"): return None
    if re.search(r"\b(credit card|instal?lments?|emi)\b", s, re.I) and accounts[dst].get("type") != "credit": return None  # paying a bill AT that bank, not moving money into the account
    who = str(person or "").strip().lower()
    if who and who in s.lower(): return None  # a named person who isn't one of the accounts
    nums = [n for n in numbers(re.sub(r"«\d+»", " ", s)) if n > 0]
    amt = abs(to_amount(amount))
    if amt not in nums: amt = nums[0] if len(nums) == 1 else 0 if nums else amt
    return {"kind": "transfer", "amount": amt, "from": accounts[src]["name"], "to": accounts[dst]["name"], "note": ""} if amt else None


NEEDS_AI = re.compile(r"[$€£¥₹]|\b(usd|usdt|usdc|btc|eth|eur|gbp|aed|sar|jpy|yen|dollars?|euros?|pounds?|dirhams?|riyals?|coins?|yesterday|kal|parso|last|ago|received|fee|charges?|on \d|\d+(?:st|nd|rd|th))\b", re.I)


def find_acc(accounts, name):
    n = str(name or "").strip().lower()
    if not n: return None
    hit = next((a for a in accounts if str(a.get("name", "")).lower() == n), None)
    if hit: return hit
    m = re.fullmatch(r"\W*(?:my\s+)?«(\d+)»\W*(?:account|bank|acc)?\W*", mark_accounts(n, accounts), re.I)  # typos and short names
    return accounts[int(m[1])] if m else None


def safe_date(v):
    t = dt.datetime.now(TZ).date()
    try: d0 = dt.date.fromisoformat(str(v)[:10])
    except ValueError: return str(t)
    return str(d0 if t - dt.timedelta(days=400) <= d0 <= t + dt.timedelta(days=1) else t)  # misread years fall back to today


def too_big(amt, acc, typed, text):
    """Misread screenshots: over the cap in base money. A figure the user typed himself is his to decide."""
    return amt * (per_unit(cur(acc)) or 1) > MAX_AMOUNT and typed not in numbers(text)


def cash_account(accounts, word):
    """'Cash'/'wallet' when exactly one account is the user's cash."""
    if not re.fullmatch(r"\W*(?:my |the )?(?:cash|wallet|hand|pocket|atm)(?: in hand)?\W*", str(word or ""), re.I): return None
    c = [a for a in accounts if a.get("type") == "cash" or re.search(r"\bcash\b", str(a.get("name", "")), re.I)]
    return c[0] if len(c) == 1 else None


def record_transfer(sender, msg_id, tx, accounts, text=""):
    amt, a, b = abs(to_amount(tx.get("amount"))), find_acc(accounts, tx.get("from")), find_acc(accounts, tx.get("to"))
    if not (a and b) or a["id"] == b["id"]:
        return "↔️ Which two accounts? e.g. *jin 5000 HBL to JazzCash*. Yours: " + ", ".join(str(x.get("name")) for x in accounts)
    typed = amt
    if not 0 < amt < float("inf"): return "🤔 How much? e.g. *jin 5000 HBL to JazzCash*."
    doc_id = "wa_" + hashlib.sha1(msg_id.encode()).hexdigest()[:20]
    now = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    paid_in, got = str(tx.get("currency") or cur(a)).upper(), 0
    if paid_in != cur(a) and known(paid_in):  # "$20 from HBL to Binance": 20 is dollars, HBL loses rupees
        if paid_in == cur(b): got = amt
        amt = convert(amt, paid_in, cur(a))
        if not amt: return f"💱 I couldn't get the {paid_in} rate right now. Send the amount in {cur(a)}."
        amt = round(amt, 8 if cur(a) in CRYPTO else 2)
    if too_big(amt, a, typed, text): return f"🤔 {money(amt, cur(a))} looks wrong. Type it yourself, e.g. *5000 HBL to JazzCash*."
    recv = abs(to_amount(tx.get("received")))
    got = got or (recv if 0 < recv <= amt else amt) if cur(a) == cur(b) else got or recv or convert(amt, cur(a), cur(b))
    if not got: return f"💱 I couldn't get the {cur(a)}→{cur(b)} rate. Add what arrived: *jin 100 USDT Binance to HBL, received 28000*."
    f = {"from": a["id"], "to": b["id"], "amount": amt, "received": got, "note": ("WhatsApp " + str(tx.get("note") or "")).strip()[:200], "date": safe_date(tx.get("date")), "createdAt": now}
    if not commit_once([{"update": {"name": f"{DOCS}/ak_vault_transfers/{doc_id}", "fields": {k: enc(v) for k, v in f.items()}}, "currentDocument": {"exists": False}},
                        balance_write(a["id"], -amt), balance_write(b["id"], got)]): return None
    remember(sender, "transfers", doc_id)
    a["balance"], b["balance"] = float(a.get("balance") or 0) - amt, float(b.get("balance") or 0) + got
    fx = f" → {money(got, cur(b))}" if cur(a) != cur(b) else ""
    return (f"↔️ *Transfer saved* · {money(amt, cur(a))}{fx}\n{a.get('name')} → {b.get('name')}\n"
            f"💰 {a.get('name')}: {money(a['balance'], cur(a))} · {b.get('name')}: {money(b['balance'], cur(b))}\n_Reply *undo* to remove._")


REPAY_RE = re.compile(r"\b(re?turn(?:ed)?|retrun(?:ed)?|repa(?:y|id)|pa(?:y|id)\s+(?:\w+\s+){0,3}back|gave\s+(?:\w+\s+){0,3}back|wapas|wapis|lauta\w*|which i owe|i owed?)\b", re.I)


def record(sender, msg_id, tx, accounts, text="", debts=()):
    if tx.get("kind") == "transfer":
        a, b = find_acc(accounts, tx.get("from")), find_acc(accounts, tx.get("to"))
        a, b = a or b and cash_account(accounts, tx.get("from")), b or a and cash_account(accounts, tx.get("to"))  # ATM withdrawal / cash deposit
        if (a or b) and not (a and b) and re.fullmatch(r"\W*(cash|wallet|atm)\W*", str(tx.get("to" if a else "from") or ""), re.I):
            return "↔️ Which cash account? Yours: " + ", ".join(str(x.get("name")) for x in accounts)
        if a and b:  # two own accounts (same one twice -> it asks)
            return record_transfer(sender, msg_id, {**tx, "from": a["name"], "to": b["name"]}, accounts, text)
        # Not two of the user's own accounts: money to/from a PERSON ("return 5k to Biya from Home Cash") -> payment or receipt
        low = (text or "").lower()
        own = a or b or find_acc(accounts, tx.get("account")) or \
            next((x for x in sorted(accounts, key=lambda x: -len(str(x.get("name", "")))) if str(x.get("name", "")).lower() in low), None)
        m = re.search(r"\b(?:to|from|ko|se)\s+([A-Za-z][\w]+(?:\s+[A-Z][\w]+)?)", text or "")
        person = tx.get("person") or (tx.get("to") if not b else "") or (tx.get("from") if not a else "") or \
            (m.group(1) if m and not find_acc(accounts, m.group(1)) else "")
        incoming = bool(b and not a) or not a and bool(re.search(r"\b(from|se|received|got|mila)\b", low) and not re.search(r"\b(to|ko|paid|gave|return|returned|diya)\b", low))
        tx = {**tx, "kind": "income" if incoming else "expense", "person": person, "account": (own or {}).get("name", tx.get("account", "")),
              "name": tx.get("name") or person or "Payment"}
    amt = abs(to_amount(tx.get("amount")))
    if tx.get("kind") in ("expense", "income", "lend", "borrow") and not amt < float("inf"):
        return "🤔 That amount looks wrong. Type it instead, e.g. *1500 petrol HBL*."
    if tx.get("kind") not in ("expense", "income", "lend", "borrow") or not amt > 0:
        return "🤔 I couldn't find a transaction there. Try: *1500 petrol HBL* or send the payment screenshot."
    acc = pick_account(accounts, tx.get("account", ""), text)
    if not acc:
        return "🏦 Which account? Add it to the message (" + ", ".join(a.get("name", "") for a in accounts) + ") or set DEFAULT_ACCOUNT."
    fx, typed = "", amt
    paid_in = str(tx.get("currency") or cur(acc)).upper()
    if paid_in != cur(acc) and known(paid_in):  # "$20 Netflix HBL": book the rupee equivalent on HBL
        conv = convert(amt, paid_in, cur(acc))
        if not conv: return f"💱 I couldn't get the {paid_in} rate right now. Send the amount in {cur(acc)}."
        fx, amt = f" ({money(amt, paid_in)})", round(conv, 8 if cur(acc) in CRYPTO else 2)
    if too_big(amt, acc, typed, text): return f"🤔 {money(amt, cur(acc))} looks wrong. Type it instead, e.g. *1500 petrol HBL*."
    date = safe_date(tx.get("date"))
    tx["name"], tx["note"] = str(tx.get("name") or "")[:80], str(tx.get("note") or "")[:200]
    now = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    note = ("WhatsApp: " + (tx.get("note") or "")).strip(" :")
    doc_id = "wa_" + hashlib.sha1(msg_id.encode()).hexdigest()[:20]  # same WhatsApp message -> same doc, so retries can't double-book
    person = str(tx.get("person") or "").strip()[:60]
    repaying = REPAY_RE.search(text or "") and match_debt(debts, person, "i_owe" if tx["kind"] == "expense" else "owes_me")  # "returned Biya's loan" settles it, it isn't a new one
    if LOAN_RE.search(text or "") and tx["kind"] in ("expense", "income") and not REPAY_RE.search(text or "") and not re.search(r"\b(instal?lments?|emi|(?:car|home|bank) loan)\b", text, re.I):  # "it's a loan" wins over the AI's guess: debts must reach the ledger
        tx = {**tx, "kind": "lend" if tx["kind"] == "expense" else "borrow"}
        if not person:
            m = re.search(r"\b(?:to|from|ko|se)\s+([A-Z][\w]+(?:\s+[A-Z][\w]+)?)", text or "")
            person = m.group(1) if m else ""
    # Money to/from a person you have an open debt with = a repayment, not an expense/income.
    debt = match_debt(debts, person, "i_owe") if tx["kind"] == "expense" else match_debt(debts, person, "owes_me") if tx["kind"] == "income" else None
    if debt or tx["kind"] in ("lend", "borrow"):
        before = sum(float(x.get("amount") or 0) for x in debts if x.get("type") == ("owes_me" if tx["kind"] == "lend" else "i_owe") and name_match(person.lower(), str(x.get("person", "")).lower())) if person and not debt else 0
        return record_debt(sender, doc_id, tx["kind"], debt, person, amt, acc, date, note, now, before)
    if tx["kind"] == "expense":
        col, sign = "expenses", -1
        cat = tx.get("category") if tx.get("category") in CATS else "other"
        who = profile_key(tx.get("for")) or FOR_OF.get(cat, "other")
        fields = {"name": tx.get("name") or "Expense", "amount": amt, "date": date, "accountId": acc["id"], "category": cat, "for": who,
                  "customCategoryName": "", "note": note, "tags": ["whatsapp"], "isRecurring": False, "frequency": "monthly", "createdAt": now}
    else:
        col, sign = "credits", 1
        cat = tx.get("category") if tx.get("category") in INCOME_CATS else "other"
        fields = {"source": tx.get("name") or "Income", "amount": amt, "date": date, "accountId": acc["id"], "note": note, "tags": ["whatsapp"],
                  "isRecurring": False, "frequency": "monthly", "incomeCategory": cat, "for": profile_key(tx.get("for")) or "other", "accountName": acc.get("name", ""), "createdAt": now}
    if not commit_once([{"update": {"name": f"{DOCS}/ak_vault_{col}/{doc_id}", "fields": {k: enc(v) for k, v in fields.items()}},
                         "currentDocument": {"exists": False}}, balance_write(acc["id"], sign * amt)]):
        return None  # duplicate delivery, already answered
    remember(sender, col, doc_id)
    new_bal = acc["balance"] = float(acc.get("balance") or 0) + sign * amt  # next item of the same screenshot sees it
    icon = "🔴" if sign < 0 else "🟢"
    warn = "\n⚠️ Balance is now negative." if new_bal < 0 else ""
    if sign < 0:
        try: warn += budget_note(cat) + monthly_note(fields["name"], date)
        except Exception as e: print("budget check failed:", repr(e), flush=True)
    m_bal = re.search(r"(?:avl\.?|available|avail\.?|current|new)\s*bal(?:ance)?\.?\s*(?:is|:)?\s*(?:pkr|rs\.?)?\s*([\d,]+(?:\.\d+)?)", text or "", re.I)
    if m_bal:  # forwarded bank SMS: does the bank agree with the app?
        bank = to_amount(m_bal.group(1))
        warn += f"\n✅ Matches the bank's balance." if abs(bank - new_bal) < 1 else \
            f"\n⚠️ Bank says {money(bank, cur(acc))}, app says {money(new_bal, cur(acc))} (off by {money(bank - new_bal, cur(acc))}). Reply *jin set {acc.get('name')} {bank:.0f}* to match."
    return (f"{icon} *{'Expense' if sign < 0 else 'Income'} saved*\n{fields.get('name') or fields.get('source')} · {money(amt, cur(acc))}{fx}\n"
            f"📂 {cat} · 🏦 {acc.get('name')} · 📅 {date}\n💰 {acc.get('name')} balance: {money(new_bal, cur(acc))}{warn}\n_Reply *undo* to remove._")


LOAN_RE = re.compile(r"\b(loan|qarz|qarza|qarzay|udhaa?r|udhar|lend|lent|borrow(?:ed)?|will (?:pay|give) (?:it )?back|return(?:s)? it|wapas karega|wapas kar dega)\b", re.I)


def record_debt(sender, doc_id, kind, debt, person, amt, acc, date, note, now, before=0.0, also=(), restore=None):
    """also/restore: writes that must happen in the same commit, and the undo step for them (an expense turned into a loan)."""
    rate = per_unit(cur(acc))
    if not rate: return f"💱 I couldn't get the {cur(acc)} rate right now. Try again in a minute."
    units, amt = amt, round(amt * rate, 2) if rate != 1 else amt  # units: what the account loses/gains; amt: what the ledger shows
    if kind in ("lend", "borrow"):
        if not person: return "🤝 Who was it? e.g. *lent 5000 to Bilal*."
        dtype, delta = ("owes_me", -units) if kind == "lend" else ("i_owe", units)  # lending: money leaves your account
        fields = {"person": person, "amount": amt, "principal": amt, "type": dtype, "note": note, "dueDate": "", "accountId": acc["id"], "accountDelta": delta, "createdAt": now}
        create = {"update": {"name": f"{DOCS}/ak_vault_debts/{doc_id}", "fields": {k: enc(v) for k, v in fields.items()}}, "currentDocument": {"exists": False}}
        if not commit_once([*also, create, balance_write(acc["id"], delta)]): return None
        if restore: remember(sender, "restore", restore)
        remember(sender, "debts", doc_id)
        return (f"🤝 *{'Lent to' if kind == 'lend' else 'Borrowed from'} {person}* · {CURRENCY} {amt:,.0f}\n🏦 {acc.get('name')} {'−' if delta < 0 else '+'}{money(units, cur(acc))}\n" +
                ((f"📒 {person} now owes you {CURRENCY} {before + amt:,.0f} in total\n" if kind == "lend" else f"📒 You now owe {person} {CURRENCY} {before + amt:,.0f} in total\n") if before else "") +
                f"_Shows under Debts. Reply *undo* to remove._")
    pay = min(amt, float(debt.get("amount") or 0))
    left = float(debt.get("amount") or 0) - pay
    over, sign = round(amt - pay, 8), -1 if debt["type"] == "i_owe" else 1
    delta = sign * round(pay / rate, 8 if cur(acc) in CRYPTO else 2)
    dfields = {"amount": enc(left), **({"settled": enc(True), "settledAt": enc(now)} if left <= 0 else {})}
    writes = [{"update": {"name": f"{DOCS}/ak_vault_debtpayments/{doc_id}", "fields": {k: enc(v) for k, v in {
                  "debtId": debt["id"], "person": debt.get("person", ""), "amount": pay, "date": date, "accountId": acc["id"], "accountDelta": delta, "note": note, "createdAt": now}.items()}},
               "currentDocument": {"exists": False}},
              {"update": {"name": f"{DOCS}/ak_vault_debts/{debt['id']}", "fields": dfields}, "updateMask": {"fieldPaths": list(dfields)},
               **({"currentDocument": {"updateTime": debt["_ut"]}} if debt.get("_ut") else {})},  # fails if the debt changed meanwhile
              balance_write(acc["id"], sign * units)]
    xcol = "expenses" if sign < 0 else "credits"
    if over > 0:  # the rest left (or reached) the account too, so it must be in the books
        who = debt.get("person", "")
        xf = {"amount": round(units - abs(delta), 8), "date": date, "accountId": acc["id"], "note": note, "tags": ["whatsapp"], "isRecurring": False, "frequency": "monthly", "for": "other", "createdAt": now,
              **({"name": f"Extra to {who}", "category": "other", "customCategoryName": ""} if sign < 0 else {"source": f"Extra from {who}", "incomeCategory": "other", "accountName": acc.get("name", "")})}
        writes.append({"update": {"name": f"{DOCS}/ak_vault_{xcol}/{doc_id}", "fields": {k: enc(v) for k, v in xf.items()}}, "currentDocument": {"exists": False}})
    if not commit_once(writes): return None
    remember(sender, "debtpayments", doc_id)
    if over > 0: remember(sender, xcol, doc_id)
    extra = f"\n➕ {CURRENCY} {over:,.0f} more than the debt: saved as {'an expense' if sign < 0 else 'income'}." if over > 0 else ""
    return (f"🤝 *{'Paid' if debt['type'] == 'i_owe' else 'Received from'} {debt.get('person')}* · {CURRENCY} {pay:,.0f}\n"
            f"{'✅ Fully settled!' if left <= 0 else f'Still {CURRENCY} {left:,.0f} left'} · 🏦 {acc.get('name')}{extra}\n_Reply *undo* to remove._")


def state_write(sender, stack, pre=None):
    return {"update": {"name": f"{DOCS}/ak_vault_botstate/{sender}", "fields": {"stack": enc(json.dumps(stack[-30:]))}}, **({"currentDocument": pre} if pre else {})}


def remember(sender, col, doc_id):
    """Undo history per sender (last 30), in Firestore so it survives restarts. Entries of one message share a group and undo together."""
    for _ in range(4):  # two messages at once: the loser reads the new list and adds to it
        try:
            stack, pre = read_stack(sender)
            fs_commit([state_write(sender, stack + [[_clock[0], col, doc_id]], pre)]); return
        except Exception as e: print("remember failed:", repr(e), flush=True)


def read_stack(sender):
    """(stack, precondition that it hasn't changed since)"""
    try: doc = http("GET", f"{FS}/ak_vault_botstate/{sender}?key={FB_KEY}", headers=auth())
    except urllib.error.HTTPError as e:
        if e.code == 404: return [], {"exists": False}
        raise
    f, pre = doc.get("fields", {}), {"updateTime": doc["updateTime"]} if doc.get("updateTime") else None
    if "stack" in f: return json.loads(dec(f["stack"])), pre
    return ([[0, dec(f["col"]), dec(f["id"])]] if "col" in f and "id" in f else []), pre  # state written before the stack existed


def recall(sender): return read_stack(sender)[0]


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
        m = re.search(rf"(?<!\w){re.escape(str(a.get('name', '')))}\s*(?:[:=]|-(?=\s))?\s*(?:rs\.?|pkr)?\s*(-?\d[\d,]*(?:\.\d+)?)\s*({UNIT})?\b", rest, re.I)
        if a.get("name") and m:
            n = to_amount(m.group(0)[m.start(1) - m.start():])
            out.append((a, n)); rest = rest[:m.start()] + " " + rest[m.end():]
    return out


def apply_balances(sender, pairs):
    if not pairs: return None
    writes = [{"update": {"name": f"{DOCS}/ak_vault_accounts/{a['id']}", "fields": {"balance": enc(n)}}, "updateMask": {"fieldPaths": ["balance"]}} for a, n in pairs]
    fs_commit(writes)
    remember(sender, "balances", json.dumps({a["id"]: float(a.get("balance") or 0) - n for a, n in pairs}))  # undo = add these back
    lines = "\n".join(f"• {a.get('name')}: {money(a.get('balance'), cur(a))} → *{money(n, cur(a))}*" for a, n in pairs)
    return f"🏦 *Balances updated*\n{lines}\n_Reply *jin undo* to put them back._"


def undo_last(sender, match=None):
    """Take back everything the last message booked (several payments on one screenshot = one undo) and unlearn it.
    match given (a correction): if that message booked several entries, only the one it names; None if that isn't clear."""
    stack, pre = read_stack(sender)
    if not stack: return "Nothing to undo."
    group = stack[-1][0]
    todo = [x for x in reversed(stack) if x[0] == group]
    live = {}
    for _, col, doc_id in todo:
        if col in ("balances", "currency", "restore"): continue
        try: live[col, doc_id] = http("GET", f"{FS}/ak_vault_{col}/{doc_id}?key={FB_KEY}", headers=auth())  # what the doc says NOW (it may have been edited or deleted in the app)
        except urllib.error.HTTPError as e:
            if e.code != 404: raise
    val = lambda d: {k: dec(v) for k, v in d.get("fields", {}).items()}
    if match is not None and len({x[2] for x in todo if x[1] != "restore"}) > 1:
        m = str(match).strip().lower()
        hit = {k[1] for k, d in live.items() if m and m in " ".join(str(val(d).get(x) or "") for x in ("name", "source", "person", "note")).lower()}
        if len(hit) != 1: return None
        todo = [x for x in todo if x[2] in hit]
    writes, done, gone = [], [], 0
    for _, col, doc_id in todo:
        if col == "balances":  # by its difference, so app entries made since are kept
            writes += [balance_write(k, v) for k, v in json.loads(doc_id).items() if v]; done.append("balances put back"); continue
        if col == "currency":
            c = json.loads(doc_id)
            writes += [{"update": {"name": f"{DOCS}/ak_vault_accounts/{c['id']}", "fields": {"currency": enc(c["currency"])}}, "updateMask": {"fieldPaths": ["currency"]}}] + ([balance_write(c["id"], c["diff"])] if c["diff"] else [])
            done.append(f"{c['name']} back in {c['currency']}"); continue
        if col == "restore":  # the expense/income that had become a loan
            c = json.loads(doc_id)
            writes += [{"update": {"name": c["name"], "fields": c["fields"]}, "currentDocument": {"exists": False}}, balance_write(c["account"], c["delta"])]
            done.append("the original entry is back"); continue
        if (col, doc_id) not in live: gone += 1; continue
        d = live[col, doc_id]; f = val(d)
        if col == "accounts" and float(f.get("balance") or 0) != float(f.get("opening", f.get("balance")) or 0):
            done.append(f"{f.get('name')} kept: it has been used since. Delete it in the app if you still want to"); continue
        writes.append({"delete": d["name"], "currentDocument": {"updateTime": d["updateTime"]}})
        a = float(f.get("amount") or 0)
        if col == "debts":  # money that moved with the loan, and any repayments made since
            for p in fs_list("debtpayments"):
                if p.get("debtId") != doc_id or ("debtpayments", p["id"]) in live: continue
                writes.append({"delete": f"{DOCS}/ak_vault_debtpayments/{p['id']}", "currentDocument": {"exists": True}})
                if p.get("accountId") and p.get("accountDelta"): writes.append(balance_write(p["accountId"], -float(p["accountDelta"])))
            p = float(f.get("principal") or a)
            back = -float(f["accountDelta"]) if f.get("accountDelta") is not None else p if f.get("type") == "owes_me" else -p
        else: back = {"expenses": a, "credits": -a, "debtpayments": -float(f.get("accountDelta") or 0), "accounts": 0, "transfers": 0}[col]
        if col == "debtpayments" and f.get("debtId"):  # put the amount back on the debt and reopen it
            writes.append({"transform": {"document": f"{DOCS}/ak_vault_debts/{f['debtId']}", "fieldTransforms": [{"fieldPath": "amount", "increment": {"doubleValue": a}}]}})
            writes.append({"update": {"name": f"{DOCS}/ak_vault_debts/{f['debtId']}", "fields": {"settled": enc(False)}}, "updateMask": {"fieldPaths": ["settled"]}})
        if col == "transfers":
            writes += [balance_write(f["from"], a), balance_write(f["to"], -float(f.get("received") or a))]
        if f.get("accountId") and back: writes.append(balance_write(f["accountId"], back))
        done.append(f"{ {'expenses': 'expense', 'credits': 'income', 'debts': 'loan', 'debtpayments': 'debt payment', 'transfers': 'transfer', 'accounts': 'account'}[col]} {f.get('name') or f.get('source') or f.get('person') or ''} {f'{a:,.0f}' if a else ''}".replace("  ", " ").strip())
    fs_commit(writes + [state_write(sender, [x for x in stack if x not in todo], pre)])  # one commit: all of it or none of it, and never twice
    try:  # a booking the user took back must not teach the bot how to read the next message
        _, _, ok, ex = chat_state(sender)
        if ok and any(len(e) > 2 and e[2] == group for e in ex): save_state(sender, ex2=[e for e in ex if len(e) < 3 or e[2] != group])
    except Exception as e: print("unlearn failed:", repr(e), flush=True)
    if not done: return "Already removed in the app."
    return "↩️ Removed the last entry and restored the balance.\n" + "\n".join(f"• {x}" for x in done)


def command(sender, cmd):
    if cmd in ("help", "hi", "menu", "start"):
        return ("🤖 *AK Vault bot*\nSend: *1500 petrol HBL*, *+80000 salary Meezan*, *lent 5000 to Bilal*, *5000 HBL to JazzCash*, a payment screenshot, a receipt PDF or a voice note.\n"
                "Paying someone you owe, or getting paid back, is matched to their debt automatically.\n"
                "Start every message with *jin*. Set balances: *jin set HBL 150000, Meezan 40000*.\n"
                "Commands: *jin balance* · *jin today* · *jin month* · *jin debts* · *jin collect* · *jin summary* · *jin profile* · *jin bills* · *jin undo* · *jin backup*\n"
                "Or just ask: *jin how much did I spend on food this week?* · *jin open a NayaPay account* · *jin remember Ammi's loan is interest free*")
    if cmd == "balance":
        accs = fs_list("accounts")
        val = lambda a: float(a.get("balance") or 0) * (per_unit(cur(a)) or 0)
        row = lambda a: f"• {a.get('name')}: {money(a.get('balance'), cur(a))}" + (f" ≈ {money(val(a))}" if cur(a) != BASE else "")
        return "🏦 *Balances*\n" + "\n".join(row(a) for a in accs) + f"\n*Total: {money(sum(val(a) for a in accs))}*" + \
               ("\n_Live rates; foreign accounts without a rate are left out._" if any(cur(a) != BASE and not per_unit(cur(a)) for a in accs) else "")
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
    if cmd in ("collect", "collections", "who owes me", "kis ne dene hain", "receivables"): return collections()
    if cmd in ("summary", "month summary", "report", "monthly report", "hisaab"): return month_summary()
    if cmd.startswith("remind ") and not cmd.startswith("remind me"): return remind(sender, cmd[7:].strip())
    m_ = re.fullmatch(r"(?:show |list |tell me |give me )?(?:the |my |all )?(?:entries |transactions )?(?:of |in |for )?(?:the )?([\w ]{1,20}?)(?: category| profile| folder| entries)?", cmd)
    if m_ and not re.search(r"\d", cmd) and len(cmd.split()) <= 8 and profile_key(m_.group(1)) in set(profiles()) - {"other"} and cmd not in ("help", "balance", "today", "month", "bills", "debts", "owe", "undo", "profile"):
        return profile_entries(profile_key(m_.group(1)))
    if cmd == "profile":
        by, m = {}, dt.datetime.now(TZ).strftime("%Y-%m")
        inc = {}
        for e in fs_since("expenses", m + "-01"):
            w = e.get("for") or FOR_OF.get(e.get("category"), "other"); by[w] = by.get(w, 0) + float(e.get("amount") or 0)
        for c in fs_since("credits", m + "-01"):
            w = c.get("for") or "other"; inc[w] = inc.get(w, 0) + float(c.get("amount") or 0)
        if not by and not inc: return "🧾 Nothing recorded this month yet."
        icons = {"home": "🏠", "kids": "🧸", "me": "🧍", "wife": "💐", "family": "👪", "other": "📦"}
        line = lambda k: f"{icons.get(k, '🏷️')} {k.title()}: " + " · ".join(x for x in (f"spent {money(by[k])}" if k in by else "", f"earned {money(inc[k])}" if k in inc else "") if x)
        return f"👤 *Profiles · {m}*\n" + "\n".join(line(k) for k in sorted(set(by) | set(inc), key=lambda k: -(by.get(k, 0) + inc.get(k, 0)))) + \
            f"\n*Spent {money(sum(by.values()))} · Earned {money(sum(inc.values()))}*"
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
    if cmd in ("undo", "undo it", "undo that", "undo last", "undo last entry", "remove last entry", "delete last entry", "cancel that"):
        return undo_last(sender)
    return None


# ---------- assistant: questions, account changes, memory ----------
ASK = """You are the user's personal accounts manager, working inside AK Vault (their finance app) over WhatsApp. Today is {today}. Currency: {cur}.
Talk like a trusted, sharp accounts manager: warm, respectful, to the point; give the figure first, then one useful observation or nudge
(overspending, a debt to collect, a bill due, a saving idea) when the DATA supports it. Answer from the DATA only; never invent numbers.
WhatsApp style (*bold* allowed, under 900 chars); reply in the user's language and register (English/Urdu/Roman Urdu), the way they write.
Memory: when the user tells you a lasting fact about themselves or their money (family, salary day, rent, goals, who someone is, how they want
things handled), add a "remember" action with it in short words; use NOTES in every answer.
You can change things by adding actions. Allowed actions:
{{"type":"create_account","name":str,"account_type":"bank"|"wallet"|"cash"|"saving"|"credit","currency":ISO code or coin ticker,"balance":number in that currency}}
{{"type":"set_currency","account":exact name,"currency":ISO code or coin ticker,"balance":number in that currency (optional)}}
{{"type":"rename_account","account":exact current name,"name":new name}}
{{"type":"set_balance","account":exact name,"balance":number}}
{{"type":"create_recurring","name":str,"amount":number,"account":exact name,"category":category id,"day":day of month 1-28}}  (a monthly bill the app books automatically)
{{"type":"make_loan","match":name of the wrongly saved expense/income,"person":who,"note":reason}}  (an entry that was really a loan: moves it to the debt ledger)
{{"type":"set_profile","match":payee or name text of past entries,"profile":short name,"date":"YYYY-MM-DD" optional}}  (tag existing entries, e.g. "put Hamza Ali's payment in V")
{{"type":"remember","note":fact or rule the user wants you to keep, e.g. "Pampers is always kids"}}
"Category", "folder" and "tag" from the user usually mean a profile. A profile is a tag: entries stay income or expense; listing a profile shows both.
Profiles: each transaction has "for" (home/kids/me/wife/family, or a profile the user created like car, business, mother); answer "how much on X" by summing amount_in_base by "for", for expenses and income.  {{"type":"forget","note":exact note to drop}}
Currencies: accounts can hold any currency or coin (yen = JPY, dollars = USD, dirham = AED, riyal = SAR, USDT/BTC/ETH on Binance). Keep the user's units:
"40,000 yen at home" = cash account currency JPY balance 40000 (NOT Rs 40000). If an existing account was opened in the wrong currency, use set_currency.
Show foreign balances in their own currency plus ≈ value in {cur} (value_in_base). Totals use value_in_base.
Bank/wallet names: NayaPay, SadaPay, JazzCash, Easypaisa, Raast = wallet; HBL, Meezan, UBL, MCB, Alfalah, Allied = bank.
Only add an action when the user clearly asks for it. To delete an account or anything else not listed, say to do it in the app (rename/merge a profile: Insights → Profiles → tap it).
{{"type":"add_entry","kind":"expense"|"income"|"lend"|"borrow"|"transfer","amount":number,"name":str,"account":exact account name,"person":who (money to/from a person),
"from":account,"to":account (transfer: both are the user's OWN accounts),"category":one of {cats} (income: {icats}),"for":profile,"date":"YYYY-MM-DD","note":str}}  (money that moved: book it, don't tell the user to resend)
{{"type":"undo_last","match":name of the wrong entry if the last message booked several}}  (when the user says your LAST booking was wrong, failed or was doubled: undo_last, then, only if something should replace it, add_entry with the corrected version, using RECENT CHAT for what isn't repeated)
Never claim something was saved or changed unless you added the action for it. If something essential is missing ask ONE short question; the user's next message may be just the answer, so read it with RECENT CHAT.
Return ONLY JSON: {{"reply":str,"actions":[...]}}
NOTES the user taught you: {notes}
DATA: {data}
RECENT CHAT: {hist}
USER: {text}"""


def chat_state(sender):
    try:
        f = http("GET", f"{FS}/ak_vault_botstate/chat_{sender}?key={FB_KEY}", headers=auth()).get("fields", {})
        j = lambda k: json.loads(dec(f.get(k, {"stringValue": "[]"})))
        return j("h"), j("notes"), True, j("ex2")  # "ex" (before Dec 2026) kept examples the user had undone: left behind on purpose
    except urllib.error.HTTPError as e:
        if e.code == 404: return [], [], True, []
        print("chat read failed:", repr(e), flush=True)
    except Exception as e:
        print("chat read failed:", repr(e), flush=True)
    return [], [], False, []  # don't save over notes we couldn't read


def save_state(sender, **fields):
    """Write only the given chat fields (h / notes / ex2): the others stay."""
    fs_commit([{"update": {"name": f"{DOCS}/ak_vault_botstate/chat_{sender}", "fields": {k: enc(json.dumps(v)) for k, v in fields.items()}}, "updateMask": {"fieldPaths": list(fields)}}])


def left():
    """Seconds left of the 60s Vercel run (handle() starts the clock); 50 keeps room to reply."""
    return 50 - (time.monotonic() - _clock[0])


_clock = [time.monotonic()]


def gemini_json(parts, temp=0.2, think=0):
    if isinstance(parts, str): parts = [{"text": parts}]
    body = {"contents": [{"parts": parts}], "generationConfig": {"responseMimeType": "application/json", "temperature": temp}}
    err = None
    for m in MODELS:  # next model on quota/overload errors, while time allows
        if left() < 8: break
        for fast in (True, False):  # small/no thinking budget = seconds faster; models that refuse the setting get a plain retry
            b = {**body, "generationConfig": {**body["generationConfig"], **({"thinkingConfig": {"thinkingBudget": think}} if fast else {})}}
            try:
                r = http("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", b, {"x-goog-api-key": GEMINI_KEY}, timeout=min(20, left() - 4))
                return json.loads(r["candidates"][0]["content"]["parts"][0]["text"])
            except urllib.error.HTTPError as e:
                err = e
                if not (fast and e.code == 400): break
            except Exception as e:
                err = e; break
    raise err or TimeoutError("no time left")


def vault_data(accounts, debts):
    since = (dt.datetime.now(TZ).date().replace(day=1) - dt.timedelta(days=1)).replace(day=1)  # this + last month
    names = {a["id"]: a.get("name") for a in accounts}
    row = lambda e, k: {"date": e.get("date"), "what": e.get("name") or e.get("source"), "amount_in_base": float(e.get("amount") or 0), **({"native": f"{e['native']} {e['cur']}"} if e.get("cur") else {}),
                        "category": e.get("category"), "for": e.get("for") or (FOR_OF.get(e.get("category"), "other") if k == "expense" else "other"), "account": names.get(e.get("accountId"), ""), "kind": k}
    tx = sorted([row(e, "expense") for e in fs_since("expenses", str(since), False)] + [row(c, "income") for c in fs_since("credits", str(since), False)],
                key=lambda r: str(r["date"]), reverse=True)[:400]  # ponytail: 2 months, 400 rows; add a date-range query when older statements are asked for
    bills, _ = due_rows(30)
    return json.dumps({"base_currency": BASE, "accounts": [{"name": a.get("name"), "type": a.get("type"), "currency": cur(a), "balance": float(a.get("balance") or 0),
                                     "value_in_base": round(float(a.get("balance") or 0) * (per_unit(cur(a)) or 0), 2)} for a in accounts],
                       "open_debts": [{"person": x.get("person"), "amount": float(x.get("amount") or 0), "due": x.get("dueDate") or "",
                                       "direction": "owes the user" if x.get("type") == "owes_me" else "user owes"} for x in debts],
                       "budgets": [{"category": b.get("category"), "limit": b.get("limit")} for b in fs_list("budgets")],
                       "bills_next_30_days": [{"date": d, "what": n, "amount": a} for d, n, a in bills], "transactions": tx}, default=str)


ACTION_RE = re.compile(r"\b(open|new|create|add|make|rename|change|call it|set|update|correct|remember|forget|yaad|bhool|khol|kholo|bana|banao|naya|nayi|naam|currency|switch|convert|fix|wrong|galat|should be|is in|monthly|recurring|track|har mahine|always|hamesha|put|tag|move|daal|dal|daalo|loan|qarz|udhaar|udhar|debt)\b", re.I)


def has_num(v): return bool(re.search(r"\d", str(v if v is not None else "")))  # "unknown" is not a balance of 0


def do_actions(sender, acts, accounts):
    by, done, notes_add, notes_drop, pairs = {str(a.get("name", "")).lower(): a for a in accounts}, [], [], [], []
    for x in acts if isinstance(acts, list) else []:
        t, name = x.get("type"), str(x.get("name") or "").strip()[:40]
        if t == "create_account" and name:
            if name.lower() in by: done.append(f"ℹ️ {name} already exists"); continue
            kind = x.get("account_type") if x.get("account_type") in ("bank", "wallet", "cash", "saving", "credit") else "bank"
            c = str(x.get("currency") or BASE).upper()
            if not known(c): c = BASE
            doc_id = "wa_" + hashlib.sha1(f"{sender}{name.lower()}{time.time()}".encode()).hexdigest()[:16]
            fs_commit([{"update": {"name": f"{DOCS}/ak_vault_accounts/{doc_id}", "fields": {k: enc(v) for k, v in {
                "name": name, "type": kind, "currency": c, "balance": to_amount(x.get("balance")), "opening": to_amount(x.get("balance")), "color": "#14b8a6", "createdAt": dt.datetime.now(dt.timezone.utc).isoformat()}.items()}},
                "currentDocument": {"exists": False}}])
            remember(sender, "accounts", doc_id); by[name.lower()] = {"id": doc_id, "name": name, "currency": c}
            v = per_unit(c) if c != BASE else None
            done.append(f"✅ Opened *{name}* ({kind}) · {money(to_amount(x.get('balance')), c)}" + (f" ≈ {money(to_amount(x.get('balance')) * v)}" if v else ""))
        elif t == "set_currency" and str(x.get("account", "")).lower() in by and known(str(x.get("currency", "")).upper()):
            a, c = by[str(x["account"]).lower()], str(x["currency"]).upper()
            f = {"currency": enc(c), **({"balance": enc(to_amount(x["balance"]))} if has_num(x.get("balance")) else {})}
            fs_commit([{"update": {"name": f"{DOCS}/ak_vault_accounts/{a['id']}", "fields": f}, "updateMask": {"fieldPaths": list(f)}}])
            remember(sender, "currency", json.dumps({"id": a["id"], "name": a.get("name"), "currency": cur(a), "diff": float(a.get("balance") or 0) - to_amount(x["balance"]) if "balance" in f else 0}))
            done.append(f"💱 *{a.get('name')}* now in {c}" + (f" · {money(to_amount(x['balance']), c)}" if "balance" in f else ""))
        elif t == "rename_account" and name and str(x.get("account", "")).lower() in by:
            a = by[str(x["account"]).lower()]
            fs_commit([{"update": {"name": f"{DOCS}/ak_vault_accounts/{a['id']}", "fields": {"name": enc(name)}}, "updateMask": {"fieldPaths": ["name"]}}])
            done.append(f"✏️ Renamed {a.get('name')} → *{name}*")
        elif t == "set_balance" and str(x.get("account", "")).lower() in by and has_num(x.get("balance")):
            pairs.append((by[str(x["account"]).lower()], to_amount(x.get("balance"))))
        elif t == "create_recurring" and name and to_amount(x.get("amount")) > 0:
            a = by.get(str(x.get("account", "")).lower()) or (accounts[0] if accounts else None)
            if not a: continue
            day = min(28, max(1, int(to_amount(x.get("day")) or dt.datetime.now(TZ).day)))
            t0 = dt.datetime.now(TZ).date()
            nxt = t0.replace(day=day) if t0.day < day else (t0.replace(day=1) + dt.timedelta(days=32)).replace(day=day)
            c = x.get("category") if x.get("category") in CATS else "bills"
            fs_commit([{"update": {"name": f"{DOCS}/ak_vault_recurring/wa_{hashlib.sha1((sender + name.lower()).encode()).hexdigest()[:16]}", "fields": {k: enc(v) for k, v in {
                "name": name, "amount": to_amount(x["amount"]), "accountId": a["id"], "type": "expense", "category": c, "frequency": "monthly", "anchorDay": day,
                "nextDate": str(nxt), "note": "WhatsApp", "createdAt": dt.datetime.now(dt.timezone.utc).isoformat()}.items()}}}])
            done.append(f"🔁 *{name}* tracked monthly · {money(to_amount(x['amount']), cur(a))} on the {day}th from {a.get('name')} (next {nxt:%d %b})")
        elif t == "set_profile" and profile_key(x.get("profile")) and str(x.get("match") or "").strip():
            p, key = profile_key(x["profile"]), str(x["match"]).strip().lower()
            hits = [e for e in history() if key in str(e.get("name", "")).lower() and (not x.get("date") or e.get("date") == x["date"])]
            if not hits: done.append(f"🔎 No entries matching “{x['match']}” in the last 3 months."); continue
            fs_commit([{"update": {"name": f"{DOCS}/ak_vault_{'credits' if e.get('income') else 'expenses'}/{e['id']}", "fields": {"for": enc(p)}}, "updateMask": {"fieldPaths": ["for"]}} for e in hits[:100]])
            for e in hits: e["for"] = p
            done.append(f"🏷️ Moved {len(hits)} entr{'y' if len(hits) == 1 else 'ies'} matching “{x['match']}” to *{p}* (still income/expense as before)")
        elif t == "make_loan" and str(x.get("match") or "").strip():
            key = str(x["match"]).strip().lower()
            e = next((e for e in sorted(history(), key=lambda e: str(e.get("date", "")), reverse=True) if key in str(e.get("name", "")).lower()), None)
            a = next((a for a in accounts if a["id"] == (e or {}).get("accountId")), None)
            if not (e and a): done.append(f"🔎 No entry matching “{x['match']}” in the last 3 months."); continue
            amt, inc = float(e.get("amount") or 0), bool(e.get("income"))
            amt = float(e.get("native") or amt)  # account units, not converted
            col = "credits" if inc else "expenses"
            old = http("GET", f"{FS}/ak_vault_{col}/{e['id']}?key={FB_KEY}", headers=auth())
            back = -amt if inc else amt  # take the entry back and book the loan (same account, same date) in ONE commit
            out = record_debt(sender, "wa_" + hashlib.sha1(("loan" + e["id"] + str(time.time())).encode()).hexdigest()[:20], "borrow" if inc else "lend", None,
                              str(x.get("person") or e.get("name") or "")[:60], amt, a, str(e.get("date")), "WhatsApp: " + str(x.get("note") or e.get("name") or ""),
                              dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                              also=[{"delete": f"{DOCS}/ak_vault_{col}/{e['id']}", "currentDocument": {"exists": True}}, balance_write(a["id"], back)],
                              restore=json.dumps({"name": f"{DOCS}/ak_vault_{col}/{e['id']}", "fields": old.get("fields", {}), "account": a["id"], "delta": -back}))
            history().remove(e)  # the same action twice in one reply finds nothing left to move
            done.append("🔁 Moved from " + ("income" if inc else "expenses") + " to the debt ledger.\n" + (out or ""))
        elif t == "remember" and x.get("note"): notes_add.append(str(x["note"])[:200])
        elif t == "forget" and x.get("note"): notes_drop.append(str(x["note"]))
    if pairs: done.append(apply_balances(sender, pairs))  # one call, so one undo puts them all back
    return done, notes_add, notes_drop


RESCUE = """
THE QUICK PARSER GOT STUCK on this message and would have replied: "{stuck}".
Work out what the user meant (use NOTES, RECENT CHAT, accounts, open debts) and, if it is money that moved, book it with add_entry."""
CORRECT_RE = re.compile(r"^\s*(no|nope|nahi|wrong|galat|incorrect|correction|actually|i said|i mean\w*)\b|\b(it|that|this|last one|last entry)\s+(was|is|should be|should have been)\b|\bnot an? (expense|income|transfer|loan)\b|\bchange (it|that)\b|\bnot (an? )?(expense|income|transfer|loan)\b|\b(expense|income|transfer|loan|kharcha|\d[\d,]*) (nahi|nai)\b|\b(undo|cancel(?:led)?|delete|remove|reverse|gh?alat|wrong|mistake|failed|twice|duplicate|correct (it|this|that)|please correct)\b|^\s*(sorry|make it|it'?s|its)\b", re.I)
BAD = ("🤔", "⚠️", "🏦 Which", "💱", "↔️ Which", "🤝 Who")  # replies that mean nothing was saved
WORD_NUM = re.compile(r"\b(hundred|thousand|lakh|lac|million|crore|sau|hazaa?r|half|double|all|full|sara|poora)\b", re.I)


def assistant(sender, text, accounts, debts, stuck="", msg_id=""):
    hist, notes, ok, _ = chat_state(sender)
    out = gemini_json(ASK.format(today=dt.datetime.now(TZ).strftime("%A %Y-%m-%d"), cur=CURRENCY, cats=CATS, icats=INCOME_CATS, notes=notes or "none",
                                 data=vault_data(accounts, debts), hist=json.dumps(hist[-8:]), text=text) + (RESCUE.format(stuck=stuck) if stuck else ""))
    acts = [a for a in out.get("actions") or [] if isinstance(a, dict)] if isinstance(out.get("actions"), list) else []
    # An entry's amount must come from the user's words (now or just before), so text hidden in DATA can't book money.
    said = set(numbers(text + " " + " ".join(str(h[1]) for h in hist[-4:])))
    entries = [a for a in acts if a.get("type") == "add_entry" and to_amount(a.get("amount")) and (abs(to_amount(a.get("amount"))) in said or WORD_NUM.search(text))][:5]
    asked_entry = any(a.get("type") == "add_entry" for a in acts)
    undo = next((a for a in acts if a.get("type") == "undo_last"), None)
    msg = ""
    if undo and asked_entry and not entries: msg = "🤔 Nothing changed yet. Tell me the correct amount and account, e.g. *no, it was 4000 from HBL*."  # never remove without the replacement
    elif entries or undo and CORRECT_RE.search(text) and "?" not in str(out.get("reply")):
        undone = undo_last(sender, undo.get("match") or "") if undo else ""
        if undone is None: msg = "🤔 That message saved several entries. Which one is wrong? Name it, e.g. *no, petrol was 250*."
        else:
            if undone: accounts, debts = fs_list("accounts"), [x for x in fs_list("debts") if not x.get("settled")]  # balances after the undo
            if len(entries) == 1:
                own = own_transfer(text, accounts, entries[0].get("amount"), entries[0].get("person"))
                if own: entries = [{**own, "date": entries[0].get("date")}]
            res = [undone]
            for i, x in enumerate(entries):
                try: res.append(record(sender, f"{msg_id or time.time()}_r{i}", x, accounts, text, debts))
                except Exception as e: print("record failed:", repr(e), flush=True); res.append("⚠️")
            if undone and any(str(x or "⚠️").startswith(BAD) for x in res[1:]): res.append("⚠️ The old entry is removed but the new one is NOT saved yet. Send it again in full.")
            elif "⚠️" in res: res.append("Couldn't save that one. Send it again.")
            msg = "\n\n".join(x for x in res if x and x != "⚠️")
    if msg:
        try:
            if ok: save_state(sender, h=(hist + [["user", text[:300]], ["bot", msg[:300]]])[-12:])  # the next "no, from HBL" must know this
        except Exception as e: print("chat save failed:", repr(e), flush=True)
        return msg
    # Actions only when the user's own words ask for one: DATA (merchant names from screenshots) can't trigger changes.
    if not ACTION_RE.search(text): acts = [a for a in acts if a.get("type") in ("remember", "forget")]  # facts are safe; money changes need the user's own words
    done, add, drop = do_actions(sender, acts, accounts)
    notes = [n for n in notes if n not in drop] + add
    msg = "\n".join([str(out.get("reply") or "").strip()] + done).strip() or "🤔 Not sure. Try *jin help*."
    hist = (hist + [["user", text[:300]], ["bot", msg[:300]]])[-12:]
    try:
        if not ok: return msg
        save_state(sender, h=hist, notes=notes[-40:])
    except Exception as e:
        print("chat save failed:", repr(e), flush=True)
    return msg


GUESS = (("debts", ("owe", "udhaar", "udhar", "debt", "lena", "dena")), ("today", ("today", "aaj")), ("balance", ("balance", "how much money", "kitne paise")),
         ("month", ("statement", "month", "mahina", "this month")), ("profile", ("profile", "kids", "wife", "bachon", "biwi")), ("bills", ("bill", "due")), ("help", ("help", "what can you")))


def guess_command(text):
    """No-AI fallback: map a plain question to a command."""
    low = text.lower()
    if re.search(r"\d", low) and not re.search(r"\?|what|how|kitn", low): return None  # looks like an entry, not a question
    return next((c for c, ks in GUESS if any(k in low for k in ks)), None)


def reply(number, text):
    http("POST", f"{AKWA_URL}/api/v1/message/{AKWA_INSTANCE}/text", {"number": number, "text": text}, {"apikey": AKWA_KEY})


def quoted_media(chat, msg_id):
    """The replied-to message, if AK WA stored media for it (recent chat history)."""
    try:
        rows = http("GET", f"{AKWA_URL}/api/v1/chat/{AKWA_INSTANCE}/messages?chat={urllib.parse.quote(chat)}&limit=50", headers={"apikey": AKWA_KEY}, timeout=8)
        return next((m for m in (rows if isinstance(rows, list) else rows.get("messages", [])) if m.get("id") == msg_id and m.get("mediaUrl")), None)
    except Exception as e:
        print("quoted lookup failed:", repr(e), flush=True)


def add_rule(sender, rule):
    _, notes, ok, _ = chat_state(sender)
    if ok and rule not in notes: save_state(sender, notes=(notes + [rule])[-40:])


def claim(key):
    """True for the first caller only (Firestore), so retries and extra cron hits do nothing."""
    return commit_once([{"update": {"name": f"{DOCS}/ak_vault_botstate/{key}", "fields": {"at": enc(time.time()), "expireAt": {
        "timestampValue": dt.datetime.fromtimestamp(time.time() + 86400 * 7, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}}}, "currentDocument": {"exists": False}}])


COLLECTIONS = ("accounts", "expenses", "credits", "debts", "investments", "settings", "budgets", "tags", "recurring", "goals", "customcats", "nwhistory", "debtpayments", "transfers")  # same list as the app


def send_backup(to):
    """The whole vault as a file in the owner's own WhatsApp; Settings > Restore backup reads it."""
    data = {c: [{k: v for k, v in x.items() if k not in ("_ut", "pinHash", "pin")} for x in fs_list(c)] for c in COLLECTIONS}
    body = json.dumps({"app": "AK-Vault", "version": 12, "exportedAt": dt.datetime.now(dt.timezone.utc).isoformat(), "data": data}, ensure_ascii=False).encode()
    n = sum(map(len, data.values()))
    http("POST", f"{AKWA_URL}/api/v1/message/{AKWA_INSTANCE}/document", {"number": to, "base64": base64.b64encode(body).decode(), "fileName": f"ak-vault-backup-{dt.datetime.now(TZ).date()}.json",
         "mimetype": "application/json", "caption": f"💾 AK Vault backup · {n} records. Restore: app → Settings → Restore backup."}, {"apikey": AKWA_KEY}, timeout=30)


def say(to, text):
    """Reply after the entry is saved: a failed reply must not claim the save failed."""
    try: reply(to, text)
    except Exception as e: print("reply failed:", repr(e), flush=True)


_busy = threading.Lock()


def handle(ev):
    t0 = time.monotonic()
    with _busy:  # ponytail: one message at a time per instance (one owner); per-sender state if more people use it
        _clock[0] = t0
        _handle(ev)


def _handle(ev):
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
    try: fresh = not d.get("id") or claim("m_" + hashlib.sha1(d["id"].encode()).hexdigest()[:20])
    except Exception:
        _seen.pop(d.get("id"), None); raise  # not claimed: let AK WA's retry through
    if not fresh: return
    try:
        if d.get("quotedId") and not d.get("mediaUrl"):  # "jin …" sent as a reply to a screenshot: read that screenshot with this text
            q = quoted_media(d.get("chat") or "", d["quotedId"])
            if q: d = {**d, "mediaUrl": q["mediaUrl"], "mimetype": {"image": "image/jpeg", "audio": "audio/ogg", "document": "application/pdf"}.get(q.get("type"), "image/jpeg")}
            elif not re.search(r"\d", text):
                return say(to, "📎 I can't open that older message. Forward the screenshot again with *jin* and your note in the caption.")
        out = command(sender, text.lower().strip(" ?!.")) if text and not d.get("mediaUrl") else None
        if out is None and text.lower().strip(" .!") in ("backup", "back up", "send backup") and not d.get("mediaUrl"): return send_backup(sender)
        if out is None and SET_RE.match(text) and not d.get("mediaUrl"):
            accs = fs_list("accounts")
            prs = parse_balances(text, accs); out = None if own_transfer(text, accs) or re.search(r"[^\W\d_]{3,}", pair_leftover(text, prs)) else apply_balances(sender, prs)  # None ("set up a NayaPay account", "balance of HBL?") -> assistant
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
            with ThreadPoolExecutor(4) as ex:  # independent reads at once, not one after another
                fa, fd = ex.submit(fs_list, "accounts"), ex.submit(fs_list, "debts")
                fs = ex.submit(chat_state, sender) if GEMINI_KEY else None
                if GEMINI_KEY: ex.submit(history)  # warms the learning cache used by the AI prompt
                accounts, debts = fa.result(), [x for x in fd.result() if not x.get("settled")]
                st = fs.result() if fs else ([], [], False, [])
            _accs[:] = [time.time(), accounts]
            tx = None
            asked = bool(GEMINI_KEY and text and not media and QUESTION_RE.search(text) and not re.search(r"\d", text))  # plain question: skip the extract call
            fixing = bool(GEMINI_KEY and text and not media and CORRECT_RE.search(text) and recall(sender))  # "no, that was a transfer": the last booking needs changing, not a second one
            if text and not media and not fixing and not NEEDS_AI.search(text):
                tx = own_transfer(text, accounts)  # certain and instant: no AI call
            if GEMINI_KEY and not asked and not fixing and not tx:
                try:
                    tx = ai_extract(text, media, mime, accounts, sorted({str(x.get("person")) for x in debts}), st[1], st[3])
                except Exception as e:
                    print("ai failed:", repr(e), flush=True)
            items = tx if isinstance(tx, list) else [tx]  # a screenshot can hold several payments
            items = [x for x in items if isinstance(x, dict)]
            if text and not media and items and all(x.get("kind") in ("ask", "ignore") for x in items) or asked or fixing:
                try: return say(to, assistant(sender, text, accounts, debts, msg_id=d.get("id") or ""))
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
            if text and not media and len(items) == 1 and items[0].get("kind") in ("expense", "income", "transfer"):  # the AI's reading is checked: own account -> own account is never an expense
                own = own_transfer(text, accounts, items[0].get("amount"), items[0].get("person"))
                if own: items = [{**own, **{k: items[0][k] for k in ("date", "currency", "received", "rule") if items[0].get(k)}}]
            sb = [x for x in items if x.get("kind") == "set_balances"] if not media else []  # a forwarded document can't rewrite balances
            rules_saved = []
            for r in {str(x.get("rule") or "").strip()[:200] for x in items} - {""}:  # standing instruction ("all V payments go to V") -> remembered
                try: add_rule(sender, r); rules_saved.append(r)
                except Exception as e: print("rule save failed:", repr(e), flush=True)
            items = [x for x in items if x.get("kind") not in ("set_balances", "ignore")] or ([] if mime.startswith("audio") else [{}])  # voice without "jin": stay quiet
            if sb:
                by = {str(a.get("name", "")).lower(): a for a in accounts}
                pairs = [(by[str(b.get("account", "")).lower()], to_amount(b.get("balance"))) for x in sb for b in x.get("balances") or []
                         if str(b.get("account", "")).lower() in by and has_num(b.get("balance"))]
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
            if len(items) > 10: res.append(f"⚠️ I saved the first 10 of {len(items)}. Not saved: " + ", ".join(f"{x.get('name') or 'entry'} {to_amount(x.get('amount')):,.0f}" for x in items[10:25]) + ". Send those again.")
            stuck = next((r for r in res if r and str(r).startswith(("↔️ Which", "🏦 Which", "🤔", "🤝 Who"))), None)
            if stuck and GEMINI_KEY and text and len(items) == 1 and left() > 15:  # don't bounce questions back: let the accounts manager sort it out
                try: res = [assistant(sender, text, accounts, debts, stuck, base)]; items = []
                except Exception as e: print("rescue failed:", repr(e), flush=True)
            out = "\n\n".join(filter(None, res + [f"📌 Remembered: {r}" for r in rules_saved]))
            if text and out:  # follow-ups ("no, from HBL") need to know what was just said; saved bookings teach the user's phrasing
                try:
                    h, _, ok, ex = chat_state(sender)
                    good = items and any(r and not str(r).startswith(BAD) for r in res)
                    told = {} if h[-2:-1] == [["user", text[:300]]] else {"h": (h + [["user", text[:300]], ["bot", out[:300]]])[-12:]}
                    desc = lambda x: f"transfer {x.get('amount')} {x.get('from')} → {x.get('to')}" if x.get("kind") == "transfer" else \
                        f"{x.get('kind')} {x.get('amount')} {x.get('name') or x.get('person') or ''} [{x.get('category') or ''}/{x.get('for') or ''}]" + (f" person={x['person']}" if x.get("person") else "")
                    if ok and (told or good): save_state(sender, **told, **({"ex2": (ex + [[text[:120], "; ".join(map(desc, items[:3])), _clock[0]]])[-25:]} if good else {}))
                except Exception as e: print("example save failed:", repr(e), flush=True)
        if out: say(to, out)
    except Exception as e:
        print("error:", repr(e), flush=True)
        try: reply(to, f"⚠️ Couldn't save that ({type(e).__name__}). Try again or type it like *1500 petrol HBL*.")
        except Exception: pass


def phone92(p):
    p = re.sub(r"\D", "", str(p or "")); p = p[2:] if p.startswith("00") else p
    return "92" + p[1:] if p.startswith("0") else p


def ask_text(x):
    return (f"Assalam o Alaikum {x.get('person')}, hope you're well. Just a gentle reminder about the {CURRENCY} {float(x.get('amount') or 0):,.0f} "
            f"pending{(' (' + str(x['note']).replace('WhatsApp:', '').strip() + ')') if str(x.get('note') or '').replace('WhatsApp:', '').strip() else ''}. Please let me know when you can return it. JazakAllah!")


def collections():
    """Who owes you (oldest first, with one-tap WhatsApp reminders) and what you owe."""
    ds = [x for x in fs_list("debts") if not x.get("settled") and float(x.get("amount") or 0) > 0]
    t = dt.datetime.now(TZ).date()
    age = lambda x: (t - dt.date.fromisoformat(str(x.get("date") or x.get("createdAt") or t)[:10])).days
    mine = sorted((x for x in ds if x.get("type") == "owes_me"), key=age, reverse=True)
    owe = sorted((x for x in ds if x.get("type") == "i_owe"), key=lambda x: str(x.get("dueDate") or "9999"))
    if not ds: return "🤝 Nobody owes you and you owe nobody. Clean books! ✅"
    out = [f"📒 *Collections* · {CURRENCY} {sum(float(x.get('amount') or 0) for x in mine):,.0f} to collect"]
    for x in mine:
        link = f"\n   ↳ wa.me/{phone92(x['phone'])}?text={urllib.parse.quote(ask_text(x))}" if x.get("phone") else ""
        out.append(f"• *{x.get('person')}*: {CURRENCY} {float(x.get('amount') or 0):,.0f} · {age(x)} days{' ⚠️' if age(x) > 30 else ''}{link}")
    if owe:
        out += ["", f"💳 *You owe* · {CURRENCY} {sum(float(x.get('amount') or 0) for x in owe):,.0f}"] + \
               [f"• {x.get('person')}: {CURRENCY} {float(x.get('amount') or 0):,.0f}{' · due ' + str(x['dueDate']) if x.get('dueDate') else ''}" for x in owe]
    return "\n".join(out + ["", "_Say *jin remind <name>* and I'll message them for you._"])


def remind(sender, who):
    """Send the polite reminder to the person directly (only when their number is saved on the debt)."""
    x = next((x for x in fs_list("debts") if x.get("type") == "owes_me" and not x.get("settled") and float(x.get("amount") or 0) > 0
              and name_match(who.lower(), str(x.get("person", "")).lower())), None)
    if not x: return f"🔎 No open debt for “{who}”. Send *jin collect* to see who owes you."
    if not x.get("phone"): return f"📱 I don't have {x.get('person')}'s number. Add it in the app (Money → Debts → {x.get('person')}), then try again."
    reply(phone92(x["phone"]), ask_text(x))
    return f"✅ Reminder sent to *{x.get('person')}* for {CURRENCY} {float(x.get('amount') or 0):,.0f}."


def month_summary(m=None):
    """Income, spending, savings rate, top categories and profiles vs last month."""
    t = dt.datetime.now(TZ).date(); m = m or t.strftime("%Y-%m")
    prev = (dt.date.fromisoformat(m + "-01") - dt.timedelta(days=1)).strftime("%Y-%m")
    ex, cr, pex = fs_since("expenses", m + "-01"), fs_since("credits", m + "-01"), fs_since("expenses", prev + "-01")
    tot = lambda r: sum(float(e.get("amount") or 0) for e in r)
    spent, got, last = tot(ex), tot(cr), tot(pex)
    by = lambda key: sorted({k: tot([e for e in ex if key(e) == k]) for k in {key(e) for e in ex}}.items(), key=lambda x: -x[1])
    lines = [f"📊 *Month summary · {m}*", f"📥 Income: {CURRENCY} {got:,.0f}", f"📤 Spent: {CURRENCY} {spent:,.0f}" +
             (f" ({'▲' if spent > last else '▼'} {abs(spent - last) / last * 100:.0f}% vs last month)" if last else ""),
             f"💰 Saved: {CURRENCY} {got - spent:,.0f}" + (f" · {(got - spent) / got * 100:.0f}% of income" if got > 0 else "")]
    if ex:
        lines += ["", "🏷️ *Top categories*"] + [f"• {k}: {CURRENCY} {v:,.0f}" for k, v in by(lambda e: e.get("category") or "other")[:3]]
        lines += ["", "👤 *Profiles*"] + [f"• {k.title()}: {CURRENCY} {v:,.0f}" for k, v in by(lambda e: e.get("for") or FOR_OF.get(e.get("category"), "other"))[:5]]
    return "\n".join(lines)


def nightly_report():
    t, m = str(dt.datetime.now(TZ).date()), dt.datetime.now(TZ).strftime("%Y-%m")
    ex = fs_since("expenses", m + "-01")
    today = sum(float(e.get("amount") or 0) for e in ex if e.get("date") == t)
    rows, now = due_rows(1)
    lines = [f"🌙 *AK Vault · {t}*", f"Spent today: {CURRENCY} {today:,.0f}", f"This month: {CURRENCY} {sum(float(e.get('amount') or 0) for e in ex):,.0f}"]
    if rows: lines += ["", "📅 *Due by tomorrow*"] + [f"• {d}{' ⚠️ overdue' if d < now else ''} {n}: {CURRENCY} {a:,.0f}" for d, n, a in rows]
    d = dt.datetime.now(TZ).date()
    for when, part in ((d.weekday() == 6, collections), ((d + dt.timedelta(days=1)).day == 1, month_summary)):  # Sundays: collections; last day: month close
        if when:
            try: lines += ["", part()]
            except Exception as e: print("report part failed:", repr(e), flush=True)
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
                day = dt.datetime.now(TZ).date()
                if not to: print("nightly report: no recipient, set REPORT_TO", flush=True)
                elif claim(f"cron_{day}"):  # once a day, whoever calls
                    try: reply(to, nightly_report())
                    finally:
                        if day.weekday() == 6: send_backup(to)  # weekly copy outside Firebase
            except Exception as e:
                print("report failed:", repr(e), flush=True)
                self.send_response(500); self.end_headers(); return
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
            try: handle(json.loads(body)); code = 200
            except Exception as e: print("webhook failed:", repr(e), flush=True); code = 500  # not claimed yet: AK WA retries
            self.send_response(code); self.end_headers(); return
        self.send_response(200); self.end_headers()  # ack fast; AK WA retries otherwise
        threading.Thread(target=handle, args=(json.loads(body),), daemon=True).start()

    def log_message(self, *a): pass


if __name__ == "__main__":
    port = int(E("PORT", "8080"))  # Render sets PORT
    print(f"AK Vault bot listening on :{port}", flush=True)
    ThreadingHTTPServer(("", port), Hook).serve_forever()
