import hashlib, hmac, json, os, threading, time, urllib.request
os.environ.update(WEBHOOK_SECRET="s3cret", ALLOWED_NUMBERS="923001234567", FIREBASE_WEB_KEY="k", AKWA_INSTANCE="vault")
import bot
REAL_FS_SINCE = bot.fs_since

calls = []
DOC = {"name": "x/ak_vault_expenses/wa", "updateTime": "t1", "fields": {"amount": {"doubleValue": 1500}, "accountId": {"stringValue": "a1"}}}
ACCS = {"documents": [{"name": "x/ak_vault_accounts/a1", "fields": {"name": {"stringValue": "HBL"}, "balance": {"integerValue": "10000"}}},
                      {"name": "x/ak_vault_accounts/a2", "fields": {"name": {"stringValue": "JazzCash"}, "balance": {"doubleValue": 500}}}]}


STATE, CLAIMED = {}, set()
import io
def fake(method, url, body=None, headers=None, raw=False, timeout=60):
    ws = (body or {}).get("writes", []) if isinstance(body, dict) else []
    if ws and all("/ak_vault_botstate/m_" in w.get("update", {}).get("name", "") for w in ws):  # message claim
        n = ws[0]["update"]["name"]
        if n in CLAIMED: raise urllib.error.HTTPError(url, 409, "exists", {}, io.BytesIO(b"ALREADY_EXISTS"))
        CLAIMED.add(n); return {}
    calls.append((method, url, body))
    for w in (body or {}).get("writes", []) if isinstance(body, dict) else []:
        if "ak_vault_botstate/" in w.get("update", {}).get("name", ""): STATE[w["update"]["name"].rsplit("/", 1)[1]] = w["update"]
        if "ak_vault_botstate/" in w.get("delete", ""): STATE.pop(w["delete"].rsplit("/", 1)[1], None)
    if method == "GET" and "ak_vault_botstate/" in url:
        k = url.split("ak_vault_botstate/")[1].split("?")[0]
        if k not in STATE: raise urllib.error.HTTPError(url, 404, "nf", {}, None)
        return STATE[k]
    return ACCS if "ak_vault_accounts?" in url else DOC if method == "GET" and "/ak_vault_expenses/wa_" in url else {}


bot.http = fake
bot.TRIGGER_RE = None  # older checks below don't use the JIN word

# no-AI parser
p = bot.quick_parse("1,500 petrol HBL")
assert p["amount"] == 1500 and p["category"] == "fuel" and p["kind"] == "expense", p
assert bot.quick_parse("+80000 salary")["kind"] == "income"
assert bot.quick_parse("hello") is None

# full webhook: signature checked, expense recorded with atomic balance decrement, reply sent
srv = bot.ThreadingHTTPServer(("127.0.0.1", 0), bot.Hook)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]


def post(ev, secret="s3cret"):
    body = json.dumps(ev).encode(); ts = str(int(time.time()))
    sig = "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/", body, {"X-AKWA-Timestamp": ts, "X-AKWA-Signature": sig})
    try: return urllib.request.urlopen(req).status
    except urllib.error.HTTPError as e: return e.code


msg = {"instance": "vault", "event": "messages.upsert", "data": {"id": "M1", "chatPhone": "923001234567", "text": "1500 petrol HBL"}}
assert post(msg, "wrong") == 401
assert post(msg) == 200
time.sleep(0.5)
commit = next(b for m, u, b in calls if u.endswith(":commit?key=k"))
doc, inc = commit["writes"]
assert doc["update"]["fields"]["amount"] == {"doubleValue": 1500.0} and doc["update"]["fields"]["accountId"] == {"stringValue": "a1"}
assert doc["currentDocument"] == {"exists": False}
assert inc["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": -1500.0}
sent = [b for m, u, b in calls if "/message/vault/text" in u][-1]
assert sent["number"] == "923001234567" and "8,500" in sent["text"], sent

# stranger is ignored
calls.clear(); post({**msg, "data": {**msg["data"], "chatPhone": "447000000000"}}); time.sleep(0.3)
assert not calls

# undo reverses the balance
calls.clear(); post({**msg, "data": {**msg["data"], "id": "M2", "text": "undo"}}); time.sleep(0.3)
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"]
assert w[0]["currentDocument"] == {"updateTime": "t1"} and "ak_vault_botstate/" in w[-1]["update"]["name"] and w[1]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": 1500.0}
# AI says "ignore" -> nothing saved even if the text has a number
bot.GEMINI_KEY = "x"; bot.ai_extract = lambda *a: {"kind": "ignore"}
calls.clear(); post({**msg, "data": {**msg["data"], "id": "M3", "text": "meeting at 5 tomorrow"}}); time.sleep(0.3)
assert not any(u.endswith(":commit?key=k") for m, u, b in calls)
# absurd amount refused; two payments in one screenshot -> two docs
bot.ai_extract = lambda *a: [{"kind": "expense", "name": "A", "amount": "1,200", "account": "HBL"}, {"kind": "expense", "name": "B", "amount": 300, "account": "HBL"}]
calls.clear(); post({**msg, "data": {**msg["data"], "id": "M4", "text": "two"}}); time.sleep(0.3)
assert sum(u.endswith(":commit?key=k") and "ak_vault_expenses/" in b["writes"][0].get("update", {}).get("name", "") for m, u, b in calls) == 2
assert "1,200" in [b for m, u, b in calls if "/message/vault/text" in u][-1]["text"]
assert "looks wrong" in bot.record("x", "M5", {"kind": "expense", "amount": 1e15}, bot.fs_list("accounts") if False else [{"id": "a1", "name": "HBL"}])
# duplicate delivery answered once
calls.clear(); post({**msg, "data": {**msg["data"], "id": "M4", "text": "two"}}); time.sleep(0.3)
assert not calls
bot.GEMINI_KEY = ""
# transfer screenshot to someone I owe -> debt payment, not an expense
accs = [{"id": "a1", "name": "HBL", "balance": 10000}]
debts = [{"id": "d1", "_ut": "u1", "person": "Usman Ali", "amount": 8000, "type": "i_owe"}]
calls.clear()
out = bot.record("923001234567", "P1", {"kind": "expense", "name": "Transfer", "amount": 3000, "person": "usman", "account": "HBL"}, accs, "", debts)
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"]
assert "ak_vault_debtpayments/" in w[0]["update"]["name"] and w[1]["update"]["fields"]["amount"] == {"doubleValue": 5000.0}, w
assert w[1]["currentDocument"] == {"updateTime": "u1"} and w[2]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": -3000.0}
assert "Still" in out and "5,000" in out, out
# paying more than owed settles it and says so
calls.clear(); out = bot.record("x", "P2", {"kind": "expense", "amount": 9000, "person": "Usman Ali"}, accs, "", debts)
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"]
assert w[1]["update"]["fields"]["settled"] == {"booleanValue": True} and "Fully settled" in out and "1,000" in out, out
# no debt match -> normal expense
calls.clear(); bot.record("x", "P3", {"kind": "expense", "amount": 500, "person": "Ahmed"}, accs, "", debts)
assert "ak_vault_expenses/" in next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"][0]["update"]["name"]
# lend creates an owes_me debt and takes money out
calls.clear(); out = bot.record("x", "P4", {"kind": "lend", "amount": 5000, "person": "Bilal"}, accs, "", [])
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"]
assert w[0]["update"]["fields"]["type"] == {"stringValue": "owes_me"} and w[1]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": -5000.0}
# undo a debt payment: restores debt + balance
PAY = {"name": "x/ak_vault_debtpayments/p", "updateTime": "t9", "fields": {"amount": {"doubleValue": 3000}, "accountId": {"stringValue": "a1"}, "debtId": {"stringValue": "d1"}, "accountDelta": {"doubleValue": -3000}}}
old_http = bot.http
bot.http = lambda m, u, b=None, headers=None, raw=False, timeout=60: (calls.append((m, u, b)), {"fields": {"col": {"stringValue": "debtpayments"}, "id": {"stringValue": "p"}}} if "botstate" in u and m == "GET" else PAY if m == "GET" else {})[1]
calls.clear(); assert "Removed" in bot.command("x", "undo")
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"]
assert w[1]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": 3000.0} and w[3]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": 3000.0}
bot.http = old_http
# bills lists due recurring + debts
bot.fs_list = lambda c: [{"name": "Rent", "amount": 45000, "nextDate": "2000-01-01", "type": "expense"}] if c == "recurring" else [{"person": "Bilal", "amount": 500, "type": "owes_me", "dueDate": "2000-01-02"}]
out = bot.command("x", "bills")
assert "Rent" in out and "Collect from Bilal" in out and "⚠️" in out, out
# serverless mode answers only after the work is done
bot.SYNC = True; calls.clear()
assert post({**msg, "data": {**msg["data"], "id": "S1", "text": "help"}}) == 200
assert any("/message/vault/text" in u for m, u, b in calls)  # reply sent before the 200
bot.SYNC = False
# LID-only sender: allowed via its LID, reply goes to the same @lid chat
bot.ALLOWED = {"923001234567", "89657660428457"}; calls.clear()
post({"instance": "vault", "event": "messages.upsert", "data": {"id": "L1", "chat": "89657660428457@lid", "sender": "89657660428457@lid", "chatPhone": "", "text": "help"}}); time.sleep(0.3)
sent = [b for m, u, b in calls if "/message/vault/text" in u]
assert sent and sent[-1]["number"] == "89657660428457@lid", sent
# stranger LID still ignored
calls.clear(); post({"instance": "vault", "event": "messages.upsert", "data": {"id": "L2", "chat": "111@lid", "sender": "111@lid", "chatPhone": "", "text": "help"}}); time.sleep(0.3)
assert not calls
# --- JIN trigger + balances ---
import re as _re
bot.TRIGGER_RE = _re.compile(r"\bjin\b", _re.I); bot.ALLOWED = {"923001234567"}
calls.clear(); post({**msg, "data": {**msg["data"], "id": "J0", "text": "dinner at 8 tonight 500"}}); time.sleep(0.3)
assert not calls, "message without JIN must be ignored"
accs = [{"id": "a1", "name": "HBL", "balance": 10000}, {"id": "a3", "name": "HBL Savings", "balance": 1}, {"id": "a2", "name": "JazzCash", "balance": 500}]
p = bot.parse_balances("set HBL Savings 2 lakh, HBL: 150,000 jazzcash 3k", accs)
assert sorted((a["id"], n) for a, n in p) == [("a1", 150000.0), ("a2", 3000.0), ("a3", 200000.0)], p
assert bot.parse_balances("set HBL 5000", accs)[0][1] == 5000.0  # one at a time works too
bot.fs_list = lambda c: [dict(x) for x in accs] if c == "accounts" else []
calls.clear(); post({**msg, "data": {**msg["data"], "id": "J1", "text": "JIN set HBL 150000, JazzCash 3000"}}); time.sleep(0.4)
w = [b for m, u, b in calls if u.endswith(":commit?key=k")][0]["writes"]
assert {x["update"]["name"].rsplit("/", 1)[1]: x["update"]["fields"]["balance"]["doubleValue"] for x in w} == {"a1": 150000.0, "a2": 3000.0}, w
txt = [b for m, u, b in calls if "/message/vault/text" in u][-1]["text"]
assert "Balances updated" in txt and "1,50,000" not in txt and "150,000" in txt, txt
calls.clear(); post({**msg, "data": {**msg["data"], "id": "J2", "text": "jin undo"}}); time.sleep(0.4)
w = [b for m, u, b in calls if u.endswith(":commit?key=k")][0]["writes"]
assert {x["transform"]["document"].rsplit("/", 1)[1]: x["transform"]["fieldTransforms"][0]["increment"]["doubleValue"] for x in w if "transform" in x} == {"a1": -140000.0, "a2": -2500.0} and "botstate" in w[-1]["update"]["name"], w
calls.clear(); post({**msg, "data": {**msg["data"], "id": "J3", "text": "jin 100 tea HBL"}}); time.sleep(0.4)
assert any("ak_vault_expenses/" in b["writes"][0].get("update", {}).get("name", "") for m, u, b in calls if u.endswith(":commit?key=k")), "jin expense should save"
# --- budget warning, today, nightly report, cron auth ---
import datetime as _dt
m0 = _dt.datetime.now(bot.TZ).strftime("%Y-%m-01"); t0 = str(_dt.datetime.now(bot.TZ).date())
bot.fs_list = lambda c: [{"category": "food", "limit": 10000}] if c == "budgets" else []
bot.fs_since = lambda c, d: [{"category": "food", "amount": 9000, "date": t0, "name": "KFC"}] if c == "expenses" else []
assert "90%" in bot.budget_note("food") and bot.budget_note("fuel") == ""
bot.fs_since = lambda c, d: [{"category": "food", "amount": 12000, "date": t0, "name": "KFC"}] if c == "expenses" else []
assert "exceeded" in bot.budget_note("food")
assert "12,000" in bot.command("x", "today") and "KFC" in bot.command("x", "today")
rep = bot.nightly_report(); assert "Spent today" in rep and "12,000" in rep, rep
import os as _os
_os.environ["CRON_SECRET"] = "cs"; bot.ALLOWED = {"923134237229", "89657660428457"}
def get(path, auth=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Authorization": auth} if auth else {})
    try: return urllib.request.urlopen(req).status
    except urllib.error.HTTPError as e: return e.code
calls.clear(); assert get("/cron") == 401 and not calls
assert get("/cron", "Bearer cs") == 200
time.sleep(0.2); sent = [b for m, u, b in calls if "/message/vault/text" in u]
assert sent and sent[-1]["number"] == "923134237229", sent
assert get("/") == 200
# --- deep-scan regressions ---
assert bot.to_amount("Rs. 1,500") == 1500 and bot.to_amount("1.5k") == 1500 and bot.to_amount("2 lakh") == 200000 and bot.to_amount(None) == 0
assert bot.match_debt([{"type": "i_owe", "person": "Ali", "amount": 5}], "Alishba", "i_owe") is None
assert bot.match_debt([{"type": "i_owe", "person": "Usman Ali", "amount": 5}], "usman", "i_owe")
a2 = [{"id": "h", "name": "HBL"}, {"id": "hs", "name": "HBL Savings"}]
assert bot.pick_account(a2, "", "paid from hbl savings")["id"] == "hs"
# retry of the same message (fresh instance, no memory) is not processed twice
bot.ALLOWED = {"923001234567"}; bot._seen.clear(); bot.fs_list = lambda c: [dict(x) for x in accs] if c == "accounts" else []
calls.clear(); m1 = {**msg, "data": {**msg["data"], "id": "R1", "text": "jin 700 lunch HBL"}}
post(m1); time.sleep(0.3); bot._seen.clear(); post(m1); time.sleep(0.3)
assert sum("ak_vault_expenses/" in b["writes"][0].get("update", {}).get("name", "") for m, u, b in calls if u.endswith(":commit?key=k")) == 1
# AI off: balance statement is not booked as an expense
bot.GEMINI_KEY = ""; calls.clear(); post({**msg, "data": {**msg["data"], "id": "R2", "text": "jin HBL 150000, JazzCash 3000"}}); time.sleep(0.3)
assert not any("ak_vault_expenses/" in b["writes"][0].get("update", {}).get("name", "") for m, u, b in calls if u.endswith(":commit?key=k"))
assert "Balances updated" in [b for m, u, b in calls if "/message/vault/text" in u][-1]["text"]
# AI set_balances from a screenshot is refused; missing balance skipped
bot.GEMINI_KEY = "x"; bot.ai_extract = lambda *a: {"kind": "set_balances", "balances": [{"account": "HBL", "balance": None}]}
calls.clear(); post({**msg, "data": {**msg["data"], "id": "R3", "text": "jin hbl update"}}); time.sleep(0.3)
assert not any(u.endswith(":commit?key=k") and "balance" in json.dumps(b) and "ak_vault_accounts" in json.dumps(b) for m, u, b in calls)
bot.GEMINI_KEY = ""
# bare "jin" answers with help
calls.clear(); post({**msg, "data": {**msg["data"], "id": "R4", "text": "jin"}}); time.sleep(0.3)
assert "AK Vault bot" in [b for m, u, b in calls if "/message/vault/text" in u][-1]["text"]
# voice note passes the trigger gate (AI decides)
seen = []; bot.ai_extract = lambda *a: seen.append(1) or {"kind": "ignore"}; bot.GEMINI_KEY = "x"
bot.http = lambda m, u, b=None, headers=None, raw=False, timeout=60: (b"OGG" if raw else fake(m, u, b, headers, raw, timeout))
class _R:
    def __init__(s): s.d = b"OGG"
    def read(s, n=-1): return s.d
    def __enter__(s): return s
    def __exit__(s, *a): pass
_orig = urllib.request.urlopen; bot.urllib.request.urlopen = lambda req, timeout=0: _orig(req) if str(getattr(req, 'full_url', req)).startswith('http://127.0.0.1') else _R()
post({**msg, "data": {**msg["data"], "id": "R5", "text": "", "type": "audio", "mimetype": "audio/ogg; codecs=opus", "mediaUrl": "/m/x.ogg"}}); time.sleep(0.3)
bot.urllib.request.urlopen = _orig; bot.http = fake; bot.GEMINI_KEY = ""
assert seen, "voice note should reach the AI"
# --- deep-scan-3 regressions ---
assert bot.to_amount("-2,500") == -2500 and bot.to_amount("Rs. 1,500") == 1500
assert bot.quick_parse("2 coffees 500")["amount"] == 500
acc3 = [{"id": "c", "name": "Cash"}]
assert bot.parse_balances("set JazzCash 3000", acc3) == [], "Cash must not match inside JazzCash"
assert bot.parse_balances("set HBL -5000", [{"id": "h", "name": "HBL"}])[0][1] == -5000
assert "couldn't find" in bot.record("x", "neg1", {"kind": "expense", "amount": 0}, [{"id": "h", "name": "HBL"}])
_rq, _http = [], bot.http
bot.http = lambda m, u, b=None, headers=None, raw=False, timeout=60: [{"document": {"name": f"x/y/{n}", "fields": {"date": {"stringValue": dd}}}} for n, dd in
    (("ok", t0), ("future", "2999-01-01"), ("old", "2000-01-01"))]
assert [x["id"] for x in REAL_FS_SINCE("expenses", m0)] == ["ok"]
bot.http = _http
bot.reply = lambda *a: (_ for _ in ()).throw(OSError("wa down"))
bot.say("1", "hi")  # must not raise
# --- smart assistant ---
bot.reply = lambda n, m: calls.append(("POST", "/message/vault/text", {"number": n, "text": m}))
assert bot.guess_command("how much do I owe?") == "debts" and bot.guess_command("aaj kitna kharcha hua") == "today"
assert bot.guess_command("1500 petrol HBL") is None and bot.guess_command("what is my balance") == "balance"
bot.GEMINI_KEY = "x"; bot.ai_extract = lambda *a: {"kind": "ask"}; asked = []
bot.fs_list = lambda c: [{"id": "a1", "name": "HBL", "balance": 100}] if c == "accounts" else []
bot.fs_since = lambda *a, **k: []
bot.gemini_json = lambda p: asked.append(p) or {"reply": "Done!", "actions": [{"type": "create_account", "name": "NayaPay", "account_type": "wallet", "balance": "2,000"},
                                                                          {"type": "create_account", "name": "hbl"}, {"type": "remember", "note": "salary on 1st"}, {"type": "delete_everything"}]}
calls.clear(); bot.handle({**msg, "data": {**msg["data"], "id": "AI1", "text": "jin open a new account, Nayapay bank"}})
newacc = [b for m, u, b in calls if isinstance(b, dict) and "ak_vault_accounts/wa_" in json.dumps(b)]
assert newacc and newacc[0]["writes"][0]["update"]["fields"]["balance"] == {"doubleValue": 2000.0}, calls
out = [b for m, u, b in calls if u == "/message/vault/text"][-1]["text"]
assert "Opened *NayaPay*" in out and "already exists" in out, out
assert any("salary on 1st" in json.dumps(b) for m, u, b in calls if isinstance(b, dict)), "note saved"
assert "DATA:" in asked[0] and "HBL" in asked[0]
bot.gemini_json = lambda p: (_ for _ in ()).throw(TimeoutError()); calls.clear()
bot.handle({**msg, "data": {**msg["data"], "id": "AI2", "text": "jin how much do I owe"}})
assert "debts" in [b for m, u, b in calls if u == "/message/vault/text"][-1]["text"].lower()
bot.GEMINI_KEY = ""
# --- audit-4 ---
D = [{"id": "d1", "type": "i_owe", "person": "Muhammad Usman", "amount": 100}, {"id": "d2", "type": "i_owe", "person": "Bilal Khan", "amount": 50}]
assert bot.match_debt(D, "Muhammad Bilal", "i_owe") is None and bot.match_debt(D, "Muhammad", "i_owe") is None
assert bot.match_debt(D, "usman", "i_owe")["id"] == "d1" and bot.match_debt(D, "bilal", "i_owe")["id"] == "d2"
assert bot.to_amount("2 crore") == 2e7
ac = [{"id": "h", "name": "HBL"}, {"id": "m", "name": "Meezan"}]
p = bot.parse_balances("paid HBL 5000 and Meezan 3000 for rent", ac)
assert len(p) == 2 and bot.re.search(r"[^\W\d_]{3,}", bot.pair_leftover("paid HBL 5000 and Meezan 3000 for rent", p))
assert not bot.re.search(r"[^\W\d_]{3,}", bot.pair_leftover("HBL 150000, Meezan 3k", bot.parse_balances("HBL 150000, Meezan 3k", ac)))
assert bot.QUESTION_RE.search("kitna kharcha hua") and not bot.ACTION_RE.search("what is my balance") and bot.ACTION_RE.search("open nayapay")
# injected actions are ignored when the user only asked a question
bot.GEMINI_KEY = "x"; bot.gemini_json = lambda *a, **k: {"reply": "Rs 100", "actions": [{"type": "set_balance", "account": "HBL", "balance": 0}]}
calls.clear(); bot.handle({**msg, "data": {**msg["data"], "id": "AI3", "text": "jin what is my HBL balance?"}})
assert not any("ak_vault_accounts/a1" in json.dumps(b) for m, u, b in calls if isinstance(b, dict) and "writes" in b), "no balance change"
# one failing item doesn't hide the saved one
bot.ai_extract = lambda *a: [{"kind": "expense", "amount": 100, "name": "A", "account": "HBL"}, {"kind": "expense", "amount": 200, "name": "B", "account": "HBL"}]
_rec = bot.record; bot.record = lambda s, mid, x, *a: (_ for _ in ()).throw(OSError()) if x["name"] == "B" else "saved A"
calls.clear(); bot.handle({**msg, "data": {**msg["data"], "id": "AI4", "text": "jin 100 A 200 B HBL"}})
r = [b for m, u, b in calls if u == "/message/vault/text"][-1]["text"]; assert "saved A" in r and "Item 2" in r, r
bot.record = _rec; bot.GEMINI_KEY = ""
A2 = [{"id": "h", "name": "HBL", "balance": 10000}, {"id": "j", "name": "JazzCash", "balance": 0}]
calls.clear(); out = bot.record("923001234567", "T1", {"kind": "transfer", "amount": "5,000", "from": "hbl", "to": "JazzCash"}, A2)
assert "HBL → JazzCash" in out and "5,000" in out, out
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"]
assert "ak_vault_transfers/wa_" in w[0]["update"]["name"] and len(w) == 3
assert "Which two" in bot.record("x", "T2", {"kind": "transfer", "amount": 5, "from": "HBL", "to": "HBL"}, A2)
# --- currencies ---
bot._rates.update(fx={"JPY": 0.58, "USD": 0.0036}, crypto={"tether": 280.0}, at=time.time() + 1e9)
assert abs(bot.per_unit("JPY") - 1 / 0.58) < 1e-9 and bot.per_unit("USDT") == 280 and bot.per_unit("PKR") == 1
assert bot.money(40000, "JPY") == "¥ 40,000" and bot.money(0.5, "BTC") == "0.5 BTC"
assert round(bot.convert(20, "USD", "PKR")) == 5556
calls.clear(); acc_y = {"id": "y", "name": "Home Cash", "balance": 0, "currency": "JPY"}
out = bot.do_actions("923001234567", [{"type": "set_currency", "account": "home cash", "currency": "jpy", "balance": 40000}], [acc_y])[0][0]
assert "now in JPY" in out and "¥ 40,000" in out, out
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"][0]
assert w["update"]["fields"]["currency"] == {"stringValue": "JPY"} and w["updateMask"]["fieldPaths"] == ["currency", "balance"]
calls.clear(); out = bot.record("923001234567", "FX1", {"kind": "expense", "amount": 20, "currency": "USD", "name": "Netflix", "account": "HBL"}, [{"id": "h", "name": "HBL", "balance": 10000}])
assert "Rs 5,556" in out and "($ 20)" in out, out
out = bot.record_transfer("923001234567", "FX2", {"amount": 100, "from": "Binance", "to": "HBL"}, [{"id": "b", "name": "Binance", "currency": "USDT", "balance": 500}, {"id": "h", "name": "HBL", "balance": 0}])
assert "100 USDT → Rs 28,000" in out, out
bot.fs_list = lambda c: [{"id": "y", "name": "Home Cash", "balance": 40000, "currency": "JPY"}, {"id": "h", "name": "HBL", "balance": 1000}] if c == "accounts" else []
b = bot.command("x", "balance"); assert "¥ 40,000 ≈ Rs 68,966" in b and "Total: Rs 69,966" in b, b
assert bot.ACTION_RE.search("Home Cash should be in yen")
# --- profiles + monthly ---
bot.fs_list = lambda c: []
bot._hist[:] = [bot._clock[0], [{"name": "Pampers", "category": "kids", "for": "kids", "date": "2026-10-05"}, {"name": "Netflix", "category": "entertainment", "date": "2026-10-03"},
                                {"name": "Netflix", "category": "entertainment", "date": "2026-11-04"}]]
assert "pampers→kids/kids" in bot.learned()
assert "every month (~4th)" in bot.monthly_note("Netflix", "2026-12-04") and bot.monthly_note("Pampers", "2026-12-04") == ""
calls.clear(); out = bot.record("923001234567", "P1", {"kind": "expense", "amount": 3200, "name": "Pampers", "category": "kids", "for": "kids", "account": "HBL"}, [{"id": "h", "name": "HBL", "balance": 9000}])
f = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"][0]["update"]["fields"]
assert f["for"] == {"stringValue": "kids"} and f["category"] == {"stringValue": "kids"}
calls.clear(); out = bot.do_actions("923001234567", [{"type": "create_recurring", "name": "Netflix", "amount": 1100, "account": "HBL", "category": "entertainment", "day": 4}], [{"id": "h", "name": "HBL"}])[0][0]
assert "tracked monthly" in out and "4th" in out, out
w = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"][0]["update"]
assert "ak_vault_recurring/wa_" in w["name"] and w["fields"]["anchorDay"] in ({"integerValue": "4"}, {"doubleValue": 4.0}), w["fields"].get("anchorDay")
bot.fs_since = lambda col, *a, **k: [{"amount": 3200, "for": "kids"}, {"amount": 500, "category": "fuel"}] if col == "expenses" else [{"amount": 90000, "for": "business"}]
p = bot.command("x", "profile"); assert "Kids: spent Rs 3,200" in p and "Me: spent Rs 500" in p and "Business: earned Rs 90,000" in p, p
# profiles grow: a new "car" profile from the AI is kept and offered next time
assert bot.profile_key("  Car!! ") == "car" and bot.profile_key("123") == ""
bot._hist[:] = [bot._clock[0], [{"name": "Oil change", "for": "car"}, {"name": "Tyre", "for": "car"}, {"name": "x", "for": "kids"}]]
assert bot.profiles()[:5] == bot.FOR[:5] and "car" in bot.profiles()
calls.clear(); bot.record("923001234567", "P2", {"kind": "income", "amount": 5000, "name": "Uber", "for": "Car", "account": "HBL"}, [{"id": "h", "name": "HBL", "balance": 0}])
f = next(b for m, u, b in calls if u.endswith(":commit?key=k"))["writes"][0]["update"]["fields"]; assert f["for"] == {"stringValue": "car"}
# --- reply to a screenshot ---
bot.GEMINI_KEY = "x"; seen = {}
bot.http = lambda m, u, b=None, headers=None, raw=False, timeout=60: calls.append((m, u, b)) or ([{"id": "IMG1", "type": "image", "mediaUrl": "/media/vault/img.jpg"}] if "/chat/" in u else {})
class R:
    headers = {}
    def __init__(s, *a, **k): pass
    def read(s, n): return b"jpegbytes"
    def __enter__(s): return s
    def __exit__(s, *a): pass
_uo = bot.urllib.request.urlopen; bot.urllib.request.urlopen = lambda *a, **k: R()
bot.ai_extract = lambda text, media, *a, **k: seen.update(text=text, media=media) or [{"kind": "income", "amount": 100000, "name": "Hamza Ali", "for": "v", "account": "HBL", "rule": "Money from or to Hamza Ali goes to profile v"}]
bot.fs_list = lambda c: [{"id": "h", "name": "HBL", "balance": 0}] if c == "accounts" else []
bot.chat_state = lambda s: ([], [], True, [])
out = []; bot.reply = lambda n, m: out.append(m)
bot.handle({**msg, "data": {**msg["data"], "id": "Q1", "text": "Jin make a new category and name it V category and put it there", "quotedId": "IMG1"}})
assert seen["media"] == b"jpegbytes" and "V category" in seen["text"], seen
assert "Remembered: Money from or to Hamza Ali" in out[-1] and "100,000" in out[-1], out
saved = [b for m, u, b in calls if isinstance(b, dict) and "writes" in b and "ak_vault_credits" in json.dumps(b)]
cw = [w for w in saved[-1]["writes"] if "ak_vault_credits" in w.get("update", {}).get("name", "")]
assert cw and cw[0]["update"]["fields"]["for"] == {"stringValue": "v"}, saved
bot.urllib.request.urlopen = _uo; bot.GEMINI_KEY = ""
# --- V profile: list + move ---
bot._hist[:] = [bot._clock[0], [{"id": "c1", "name": "Hamza Ali", "amount": 100000, "date": "2026-12-07", "for": "v", "income": True},
                                {"id": "e1", "name": "V supplier", "amount": 30000, "date": "2026-12-06", "for": "v", "category": "other"},
                                {"id": "e2", "name": "Hamza Ali", "amount": 5000, "date": "2026-11-02", "category": "other"}]]
_c = bot._clock[0]; bot.history = lambda: bot._hist[1]
for q in ("v", "tell me the entries of v category", "show v entries", "v profile"):
    r = bot.command("x", q); assert r and "In: Rs 100,000" in r and "Out: Rs 30,000" in r and "Net: Rs 70,000" in r, (q, r)
assert bot.command("x", "1500 petrol hbl") is None
calls.clear(); r = bot.do_actions("923001234567", [{"type": "set_profile", "match": "hamza", "profile": "V"}], [])[0][0]
assert "Moved 2 entries" in r, r
w = next(b for m, u, b in calls if isinstance(b, dict) and "writes" in b)["writes"]
assert {x["update"]["name"].split("/")[-2] for x in w} == {"ak_vault_credits", "ak_vault_expenses"} and w[0]["updateMask"] == {"fieldPaths": ["for"]}
assert bot.ACTION_RE.search("put hamza payment in V")
# --- loans go to the debt ledger ---
W = [{"id": "w", "name": "My Wallet", "balance": 200000}]
calls.clear(); out = bot.record("923001234567", "L1", {"kind": "expense", "amount": "140k", "name": "Shahrukh wedding", "person": "", "account": "My Wallet"}, W,
                               "140k give to Shahrukh for his Wedding its a Loan from My wallet")
assert "Lent to Shahrukh" in out and "140,000" in out, out
assert any("ak_vault_debts" in json.dumps(b) for m, u, b in calls if isinstance(b, dict)) and not any("ak_vault_expenses" in json.dumps(b) for m, u, b in calls if isinstance(b, dict))
# fix an entry that was saved as an expense
bot._hist[:] = [bot._clock[0], [{"id": "x9", "name": "Shahrukh wedding", "amount": 140000, "date": "2026-12-09", "accountId": "w", "category": "other"}]]
calls.clear(); r = bot.do_actions("923001234567", [{"type": "make_loan", "match": "shahrukh", "person": "Shahrukh", "note": "wedding"}], W)[0][0]
assert "debt ledger" in r and "Lent to Shahrukh" in r, r
ws = [w for m, u, b in calls if isinstance(b, dict) and "writes" in b for w in b["writes"]]
assert any(w.get("delete", "").endswith("ak_vault_expenses/x9") for w in ws) and any("ak_vault_debts" in json.dumps(w) for w in ws)
assert bot.ACTION_RE.search("that shahrukh entry was a loan")
# --- accounts manager: memory + style + running balance ---
out = bot.record("923001234567", "L2", {"kind": "lend", "amount": 10000, "person": "Shahrukh", "account": "My Wallet"}, [{"id": "w", "name": "My Wallet", "balance": 50000}], "", [{"type": "owes_me", "person": "Shahrukh", "amount": 140000}])
assert "now owes you Rs 150,000 in total" in out, out
saved_state = []
bot.save_state = lambda s, **f: saved_state.append(f)
bot.chat_state = lambda s: ([], ["salary comes on the 1st"], True, [["2k petrol", "expense 2000 Petrol [fuel/me]"]])
cap = {}
bot.gemini_json = lambda p, *a: cap.setdefault("p", p) and {"reply": "Noted ✅", "actions": [{"type": "remember", "note": "wife is Sana"}, {"type": "set_balance", "account": "HBL", "balance": 0}]}
bot.GEMINI_KEY = "x"
r = bot.assistant("923001234567", "my wife's name is Sana", [{"id": "h", "name": "HBL", "balance": 5}], [])
assert "Noted" in r and saved_state and "wife is Sana" in saved_state[-1]["notes"] and "salary comes on the 1st" in saved_state[-1]["notes"], saved_state
assert "accounts manager" in cap["p"] and "salary comes on the 1st" in cap["p"]
p = bot.PROMPT.format(today="t", tz="z", accounts=[], people="none", cats=[], icats=[], base="PKR", owner="o", fors=[], learned="", rules="", text="x", examples="  “2k petrol” → expense 2000 Petrol")
assert "2k petrol" in p
bot.GEMINI_KEY = ""
# --- collections, reminders, month summary ---
D3 = [{"id": "d1", "type": "owes_me", "person": "Shahrukh", "amount": 140000, "phone": "0300 1234567", "date": "2026-10-01", "note": "WhatsApp: wedding"},
      {"id": "d2", "type": "i_owe", "person": "Bilal", "amount": 5000, "dueDate": "2026-12-20"}]
bot.fs_list = lambda c: D3 if c == "debts" else []
c = bot.command("x", "collect"); assert "Shahrukh" in c and "140,000" in c and "wa.me/923001234567?text=" in c and "You owe" in c and "⚠️" in c, c
sent = []; bot.reply = lambda n, m: sent.append((n, m))
r = bot.command("x", "remind shahrukh"); assert "Reminder sent" in r and sent[-1][0] == "923001234567" and "wedding" in sent[-1][1], (r, sent)
assert "No open debt" in bot.command("x", "remind usman")
assert bot.phone92("+92 300 1234567") == "923001234567" and bot.phone92("00923001234567") == "923001234567"
bot.fs_since = lambda col, d, *a, **k: ([{"amount": 30000, "category": "food", "for": "home"}, {"amount": 10000, "category": "fuel"}] if d.startswith(bot.dt.datetime.now(bot.TZ).strftime("%Y-%m")) else [{"amount": 50000}]) if col == "expenses" else [{"amount": 100000}]
s = bot.command("x", "summary"); assert "Income: Rs 100,000" in s and "Spent: Rs 40,000 (▼ 20% vs last month)" in s and "60% of income" in s and "Home" in s, s
# --- money to a person is never a transfer ---
AC = [{"id": "hc", "name": "Home Cash", "balance": 20000}]
calls.clear()
out = bot.record("923001234567", "B1", {"kind": "transfer", "amount": "5k", "from": "Home Cash", "to": "Biya"}, AC, "i return 5k to Biya from Home Cash", [{"id": "db", "type": "i_owe", "person": "Biya", "amount": 15000}])
assert "Paid Biya" in out and "10,000 left" in out, out
out = bot.record("923001234567", "B2", {"kind": "transfer", "amount": 3000, "from": "Home Cash", "to": "Sana"}, AC, "gave 3000 to Sana from Home Cash", [])
assert "Expense saved" in out and "Which two" not in out, out
out = bot.record("923001234567", "B3", {"kind": "transfer", "amount": 2000, "from": "Ali", "to": "Home Cash"}, AC, "got 2000 from Ali in Home Cash", [])
assert "Income saved" in out, out
# --- rescue: stuck parse goes to the accounts manager, which books it ---
bot.GEMINI_KEY = "x"; bot.chat_state = lambda s: ([], [], True, []); bot.save_state = lambda *a, **k: None
bot.fs_list = lambda c: [{"id": "hc", "name": "Home Cash", "balance": 20000}] if c == "accounts" else []
bot.ai_extract = lambda *a, **k: [{"kind": "transfer", "amount": 5000, "from": "", "to": ""}]
bot.gemini_json = lambda p, *a: {"reply": "", "actions": [{"type": "add_entry", "kind": "expense", "amount": 5000, "name": "Biya", "person": "Biya", "account": "Home Cash"}]} if "GOT STUCK" in p else {}
out = []; bot.reply = lambda n, m: out.append(m)
bot.handle({**msg, "data": {**msg["data"], "id": "RS1", "text": "Jin i retrun 5k to Biya from Home Cash which"}})
assert out and "Expense saved" in out[-1] and "Which two" not in out[-1], out
bot.GEMINI_KEY = ""
# --- Biya, all shapes the AI might return ---
HC = [{"id": "hc", "name": "Home Cash", "balance": 20000}, {"id": "w", "name": "My Wallet", "balance": 500}]
for tx in ({"kind": "transfer", "amount": "5k", "from": "", "to": ""}, {"kind": "transfer", "amount": "5k", "from": "Home Cash", "to": "Biya"},
           {"kind": "transfer", "amount": "5k", "from": "", "to": "Biya", "account": "Home Cash"}, {"kind": "transfer", "amount": "5k", "from": "Biya", "to": ""}):
    out = bot.record("923001234567", "BX" + str(id(tx)), tx, HC, "Jin i retrun 5k to Biya from Home Cash which", [{"id": "db", "type": "i_owe", "person": "Biya", "amount": 15000}])
    assert "Paid Biya" in out and "Which two" not in out, (tx, out)
# --- bank SMS balance check ---
HB = [{"id": "h", "name": "HBL", "balance": 50000}]
out = bot.record("923001234567", "SMS1", {"kind": "expense", "amount": 2000, "name": "POS purchase", "account": "HBL"}, HB, "PKR 2,000.00 debited from HBL a/c via POS. Avl Bal PKR 48,000.00")
assert "Matches the bank" in out, out
out = bot.record("923001234567", "SMS2", {"kind": "expense", "amount": 1000, "name": "ATM", "account": "HBL"}, HB, "PKR 1,000 withdrawn. Available balance: 45,500")
assert "Bank says Rs 45,500" in out and "jin set HBL 45500" in out, out
# --- own-account transfers are decided by code (Dec 30: "300000 transfer from Albarak Bank to Habib Metro" was booked as an expense, twice) ---
MINE = [{"id": n, "name": n, "balance": 1000000} for n in ("My Wallet", "Bank Islami", "Albarak Bank", "NayaPay", "Askari Bank", "Home Cash", "Habib Metro", "HBL", "JazzCash")]
YES = {"300000 transfer from Albarak Bank to Habib Metro between accounts": ("Albarak Bank", "Habib Metro", 300000),
       "read it carefully 300000 transfer from Albarak Bank to Habib Metro between accounts": ("Albarak Bank", "Habib Metro", 300000),
       "5000 HBL to JazzCash": ("HBL", "JazzCash", 5000), "moved 10k from albaraka to nayapay": ("Albarak Bank", "NayaPay", 10000),
       "send 2 lakh to habib metro from askari": ("Askari Bank", "Habib Metro", 200000), "hbl se 5000 jazzcash mein": ("HBL", "JazzCash", 5000),
       "transfer 1,500 from my HBL account to my wallet": ("HBL", "My Wallet", 1500), "50000 from bank islami into home cash": ("Bank Islami", "Home Cash", 50000),
       "Albarak -> Habib Metro 7000": ("Albarak Bank", "Habib Metro", 7000), "paid 20k from HBL to Askari Bank": ("HBL", "Askari Bank", 20000)}
for q, (a, b, n) in YES.items():
    r = bot.own_transfer(q, MINE); assert r and (r["from"], r["to"], r["amount"]) == (a, b, n), (q, r)
for q in ("paid 5000 to Biya from Home Cash", "1500 petrol HBL", "sent 5000 from HBL to Ali", "5000 from HBL to JazzCash of Ali", "5000 from HBL to Ali's JazzCash", "did I transfer 5000 from HBL to JazzCash?",
          "don't transfer 5000 from HBL to JazzCash", "got 5000 from Ali in HBL", "paid 5000 rent from HBL", "HBL 5000, JazzCash 3000", "bought cash register 5000 from HBL"):
    assert bot.own_transfer(q, MINE) is None, (q, bot.own_transfer(q, MINE))
import importlib
def fresh(ai, brain=None):
    """A clean bot with a tiny in-memory vault: replies, balances and books are all checkable."""
    b = importlib.reload(bot); db = {"accounts": {a["id"]: {"name": a["name"], "balance": 1000000.0} for a in MINE}, "debts": {}}
    def h(m, u, body=None, headers=None, raw=False, timeout=60):
        if ":commit" in u:
            ws = body["writes"]; key = lambda n: (n.split("ak_vault_")[1].split("/")[0], n.rsplit("/", 1)[1])
            for w in ws:
                if w.get("currentDocument", {}).get("exists") is False:
                    c, i = key(w["update"]["name"])
                    if i in db.get(c, {}): raise urllib.error.HTTPError(u, 409, "x", {}, io.BytesIO(b"ALREADY_EXISTS"))
                elif w.get("currentDocument", {}).get("exists"):
                    c, i = key(w.get("delete") or w["update"]["name"])
                    if i not in db.get(c, {}): raise urllib.error.HTTPError(u, 404, "x", {}, io.BytesIO(b"NOT_FOUND"))
            for w in ws:
                if "update" in w:
                    c, i = key(w["update"]["name"]); new = {k: b.dec(v) for k, v in w["update"]["fields"].items()}
                    old = db.setdefault(c, {}).get(i, {}); db[c][i] = {**old, **new} if "updateMask" in w else new
                elif "delete" in w: c, i = key(w["delete"]); db.get(c, {}).pop(i, None)
                else:
                    c, i = key(w["transform"]["document"]); f = w["transform"]["fieldTransforms"][0]
                    d = db[c].setdefault(i, {}); d[f["fieldPath"]] = float(d.get(f["fieldPath"], 0)) + f["increment"]["doubleValue"]
            return {}
        if ":runQuery" in u:
            c = body["structuredQuery"]["from"][0]["collectionId"][9:]
            return [{"document": {"name": f"x/ak_vault_{c}/{i}", "fields": {k: b.enc(v) for k, v in d.items() if v is not None}}} for i, d in db.get(c, {}).items()]
        if "ak_vault_" in u:
            path = u.split("ak_vault_")[1].split("?")[0]; c, _, i = path.partition("/"); doc = lambda i, d: {"name": f"p/ak_vault_{c}/{i}", "updateTime": "t", "fields": {k: b.enc(v) for k, v in d.items() if v is not None}}
            if i:
                if i not in db.get(c, {}): raise urllib.error.HTTPError(u, 404, "x", {}, io.BytesIO(b""))
                return doc(i, db[c][i])
            return {"documents": [doc(i, d) for i, d in db.get(c, {}).items()]}
        raise AssertionError(u)
    b.http, b.GEMINI_KEY, out, prompts = h, "x", [], []
    b.reply = lambda n, x: out.append(x)
    def brainy(p, temp=0.2, think=0):
        prompts.append(p)
        return ai if isinstance(p, list) else brain
    b.gemini_json = brainy; b.auth = lambda: {}
    n = [0]
    def send(x):
        n[0] += 1; out.clear(); b.handle({"event": "messages.upsert", "instance": "vault", "data": {"id": f"N{time.time()}{n[0]}", "chatPhone": "923001234567", "type": "text", "text": "Jin " + x}}); return out[-1] if out else None
    bal = lambda a: db["accounts"][a]["balance"]
    return b, db, send, bal, prompts
WRONG = {"kind": "expense", "amount": 300000, "name": "transfer", "account": "Albarak Bank", "category": "other"}
b, db, send, bal, prompts = fresh(WRONG)
for q in list(YES)[:2]:  # the user's exact messages, with the AI answering wrongly
    r = send(q); assert "Transfer saved" in r and (bal("Albarak Bank"), bal("Habib Metro")) == (700000, 1300000) and not db.get("expenses"), r
    r = send("undo"); assert "transfer 300,000" in r and (bal("Albarak Bank"), bal("Habib Metro")) == (1000000, 1000000), r
assert not prompts, "certain transfers need no AI call"
r = send("300000 transfer from Albarak Bank to Habib Metro on 28 December"); assert "Transfer saved" in r and not db.get("expenses") and prompts, r  # AI asked (date), still can't make it an expense
send("undo")
# undo unlearns, and undoes a whole message, several steps back
b, db, send, bal, prompts = fresh([{"kind": "expense", "amount": 100, "name": "A", "account": "HBL"}, {"kind": "expense", "amount": 200, "name": "B", "account": "HBL"}])
send("100 A and 200 B HBL"); assert bal("HBL") == 999700
b.gemini_json = lambda *a, **k: {"kind": "expense", "amount": 50, "name": "C", "account": "HBL"}
send("50 C HBL"); assert bal("HBL") == 999650 and len(json.loads(db["botstate"]["chat_923001234567"]["ex2"])) == 2
send("undo"); assert bal("HBL") == 999700 and len(json.loads(db["botstate"]["chat_923001234567"]["ex2"])) == 1
r = send("undo"); assert bal("HBL") == 1000000 and not db["expenses"] and "A 100" in r and "B 200" in r and json.loads(db["botstate"]["chat_923001234567"]["ex2"]) == [], r
assert send("undo") == "Nothing to undo."
# correcting the last entry replaces it, never double-books
b, db, send, bal, prompts = fresh({"kind": "expense", "amount": 5000, "name": "transfer", "account": "HBL"},
                                  {"reply": "Fixed", "actions": [{"type": "undo_last"}, {"type": "add_entry", "kind": "transfer", "amount": 5000, "from": "HBL", "to": "JazzCash"}]})
send("5000 moved out HBL"); assert bal("HBL") == 995000
r = send("no that was a transfer to JazzCash"); assert (bal("HBL"), bal("JazzCash")) == (995000, 1005000) and not db["expenses"] and len(db["transfers"]) == 1 and "Removed" in r, r
# text hidden in the data can't book money the user never mentioned
b, db, send, bal, prompts = fresh({"kind": "ask"}, {"reply": "Your balance is fine", "actions": [{"type": "add_entry", "kind": "expense", "amount": 99999, "name": "evil", "account": "HBL"}]})
send("how is my balance looking"); assert bal("HBL") == 1000000 and not db.get("expenses")
# repaying a loan settles it (the word "loan" used to open a second one); paying more than the debt keeps the balance true
b, db, send, bal, prompts = fresh({"kind": "expense", "amount": 6000, "name": "Biya", "person": "Biya", "account": "HBL"})
db["debts"]["d"] = {"type": "i_owe", "person": "Biya", "amount": 5000.0, "settled": False}
r = send("returned 6000 loan to Biya from HBL"); assert "Paid Biya" in r and "Fully settled" in r and bal("HBL") == 994000 and list(db["expenses"].values())[0]["amount"] == 1000, r
send("undo"); assert bal("HBL") == 1000000 and db["debts"]["d"]["amount"] == 5000 and not db["debts"]["d"]["settled"] and not db["expenses"]

# ---------- council, Dec 2026 ----------
def run(ai, brain=None, *msgs):
    v = fresh(ai, brain); return (*v[:4], [v[2](m) for m in msgs])
books = lambda db: sum(len(db.get(c, {})) for c in ("expenses", "credits", "transfers", "debts", "debtpayments"))
# amounts with units, rs glued on, Urdu word order
for q, n in {"3 lakhs transfer from Albarak Bank to Habib Metro": 300000, "3 lacs albarak to habib metro": 300000, "50 thousand from Albarak Bank to Habib Metro": 50000, "50 hazar albarak se habib metro": 50000,
             "1.5 million from Albarak Bank to Habib Metro": 1500000, "Rs.300000 from Albarak Bank to Habib Metro": 300000, "300000rs from Albarak Bank to Habib Metro": 300000,
             "Habib Metro mein 300000 Albarak Bank se dale": 300000, "Albarak Bank se 300000 nikal ke Habib Metro mein dale": 300000, "300000 Albarak Bank se Habib Metro ke account mein transfer kiye": 300000,
             "300000 from Albarak Bank to Habib Metro, not an expense": 300000}.items():
    r = bot.own_transfer(q, MINE); assert r and (r["from"], r["to"], r["amount"]) == ("Albarak Bank", "Habib Metro", n), (q, r)
for q in ("undo 5000 HBL to JazzCash", "5000 HBL to JazzCash failed", "5000 HBL to JazzCash booked twice", "cancel the 5000 HBL to JazzCash", "5000 HBL to JazzCash and 5000 rent", "sent 5000 from HBL to JazzCash Ahmed bhai",
          "Ahmed ne 5000 HBL se JazzCash mein bheje", "credit card bill 25000 from HBL to Habib Metro", "will transfer 5000 HBL to JazzCash"):
    assert bot.own_transfer(q, MINE) is None, (q, bot.own_transfer(q, MINE))
for v, n in {"2 million": 2e6, "3 lakhs": 3e5, "20 hazar": 2e4, "1.5 crore": 1.5e7, "5 sau": 500, "5 kg": 5, "10 crates": 10}.items(): assert bot.to_amount(v) == n, (v, bot.to_amount(v))
EXP = lambda n, a="HBL", **k: {"kind": "expense", "amount": n, "name": "x", "account": a, "category": "other", **k}
UNDO = {"type": "undo_last"}
# "update: paid …" is a payment, not a new balance
b, db, send, bal, _ = run(EXP(5000), None, "update: paid HBL 5000 for rent"); assert bal("HBL") == 995000
b, db, send, bal, _ = run(EXP(5000), None, "set HBL 3 lakhs"); assert bal("HBL") == 300000
# corrections: never double-booked, never removed without the replacement
b, db, send, bal, _ = run(EXP(300000, "Albarak Bank"), {"reply": "ok", "actions": [UNDO, {**EXP(300000, "Albarak Bank"), "type": "add_entry"}]}, "300000 sent Albarak Bank")
r = send("please correct, 300000 transfer from Albarak Bank to Habib Metro"); assert (bal("Albarak Bank"), bal("Habib Metro")) == (700000, 1300000) and books(db) == 1, r
b, db, send, bal, _ = run(EXP(5000), {"reply": "ok", "actions": [UNDO, {**EXP(77), "type": "add_entry"}]}, "5000 x HBL")
r = send("no that was wrong"); assert bal("HBL") == 995000 and "Nothing changed" in r, r
b, db, send, bal, _ = run(EXP(5000), {"reply": "ok", "actions": [UNDO, {"type": "add_entry", "kind": "transfer", "amount": 5000, "from": "HBL", "to": "HBL"}]}, "5000 x HBL")
r = send("sorry, 5000 was moved to somewhere"); assert "NOT saved" in r and books(db) == 0 and bal("HBL") == 1000000, r
real = b.record; send("5000 x HBL")
b.record = lambda *a, **k: (_ for _ in ()).throw(OSError()); r = send("no, 5000 x HBL again"); assert "NOT saved" in r, r; b.record = real
b, db, send, bal, _ = run(EXP(5000), {"reply": "Which account was it?", "actions": [UNDO]}, "5000 x HBL"); r = send("no that is wrong"); assert "Which account" in r and bal("HBL") == 995000, r
two = [{**EXP(100), "name": "Milk"}, {**EXP(200), "name": "Petrol"}]
b, db, send, bal, _ = run(two, {"reply": "ok", "actions": [{**UNDO, "match": "petrol"}, {**EXP(250), "name": "Petrol", "type": "add_entry"}]}, "100 milk 200 petrol HBL")
r = send("no petrol was 250"); assert bal("HBL") == 999650 and sorted(e["amount"] for e in db["expenses"].values()) == [100, 250], r
b, db, send, bal, _ = run(two, {"reply": "ok", "actions": [UNDO, {**EXP(250), "type": "add_entry"}]}, "100 milk 200 petrol HBL"); r = send("no it was 250"); assert "Which one" in r and bal("HBL") == 999700, r
# expense -> loan: one commit, once, and undo brings the expense back
L = {"type": "make_loan", "match": "x", "person": "Bilal"}
b, db, send, bal, _ = run(EXP(5000), {"reply": "ok", "actions": [L, L]}, "5000 x HBL"); b._hist[0] = None
b.ai_extract = lambda *a: {"kind": "ask"}; r = send("make x a loan"); assert bal("HBL") == 995000 and not db["expenses"] and len(db["debts"]) == 1, (r, db)
send("undo"); assert bal("HBL") == 995000 and len(db["expenses"]) == 1 and not db["debts"], db
# undo a loan that was partly repaid in the app
b, db, send, bal, _ = run({"kind": "lend", "amount": 5000, "person": "Bilal", "account": "HBL"}, None, "lent 5000 to Bilal HBL"); D = next(iter(db["debts"]))
db["debtpayments"] = {"p": {"debtId": D, "amount": 2000.0, "accountId": "HBL", "accountDelta": 2000.0}}; db["accounts"]["HBL"]["balance"] += 2000
send("undo"); assert bal("HBL") == 1000000 and books(db) == 0, db
# an opened account that has money moved in it stays; "unknown" is not zero; currency change can be undone
b, db, send, bal, _ = run({"kind": "ask"}, {"reply": "ok", "actions": [{"type": "create_account", "name": "Sada", "balance": 0}]}, "open a Sada account"); S = next(i for i in db["accounts"] if i.startswith("wa_"))
db["accounts"][S]["balance"] = 50000.0; r = send("undo"); assert S in db["accounts"] and "kept" in r, r
b, db, send, bal, _ = run({"kind": "ask"}, {"reply": "ok", "actions": [{"type": "set_balance", "account": "HBL", "balance": "unknown"}]}, "set my hbl to something"); assert bal("HBL") == 1000000
b, db, send, bal, _ = fresh({"kind": "ask"}, {"reply": "ok", "actions": [{"type": "set_currency", "account": "Home Cash", "currency": "JPY", "balance": 40000}]}); b._rates.update(fx={"JPY": .5, "USD": 1 / 280}, crypto={}, at=time.time())
send("change home cash currency to yen"); assert db["accounts"]["Home Cash"]["currency"] == "JPY" and bal("Home Cash") == 40000; send("undo"); assert db["accounts"]["Home Cash"]["currency"] == "PKR" and bal("Home Cash") == 1000000
# sanity cap in rupees; the user's own typed figure is allowed; "received" can't be negative
b, db, send, bal, _ = fresh(EXP(4000000, currency="USD")); b._rates.update(fx={"USD": 1 / 280}, crypto={}, at=time.time())
r = send("paid the thing HBL"); assert "looks wrong" in r and books(db) == 0, r
b, db, send, bal, _ = run(EXP(9000000), None, "9000000 plot HBL"); assert bal("HBL") == -8000000
A = [{"id": "h", "name": "HBL", "balance": 1e6}, {"id": "j", "name": "JazzCash", "balance": 0.0}, {"id": "c", "name": "Home Cash", "type": "cash", "balance": 0.0}, {"id": "u", "name": "Binance", "currency": "USD", "balance": 100.0}]
db["accounts"].update({a["id"]: dict(a) for a in A}); b._rates.update(fx={"USD": 1 / 280}, crypto={}, at=time.time())
b.record("s", "T1", {"kind": "transfer", "amount": 5000, "received": -28000, "from": "HBL", "to": "JazzCash"}, A); assert db["accounts"]["j"]["balance"] == 5000
b.record("s", "T2", {"kind": "transfer", "amount": 20000, "from": "HBL", "to": "Cash"}, A, "withdrew 20000 cash from HBL"); assert db["accounts"]["c"]["balance"] == 20000  # ATM withdrawal is not income
# $20 from a dollar account pays Rs 5,600 of a rupee debt
db["debts"]["r"] = {"type": "i_owe", "person": "Biya", "amount": 10000.0, "settled": False}
r = b.record("s", "T3", {"kind": "expense", "amount": 20, "person": "Biya", "account": "Binance"}, A, "", [{"id": "r", **db["debts"]["r"]}]); assert db["debts"]["r"]["amount"] == 4400 and db["accounts"]["u"]["balance"] == 80, (r, db["debts"])
# loans: instalments and repayments don't open a loan
for q in ("paid car loan 25000 from HBL", "returned 5000 loan to Bilal from HBL"):
    b, db, send, bal, _ = run(EXP(5000, person="Bilal"), None, q); assert not db["debts"] and len(db["expenses"]) == 1, q
# more than 10 payments on one screenshot: said, not hidden
b, db, send, bal, r = run([EXP(10) for _ in range(12)], None, "all these HBL"); assert "first 10 of 12" in r[0] and bal("HBL") == 999900, r
# a failed claim lets the webhook retry through
b, db, send, bal, _ = fresh(EXP(5000)); good, ev = b.http, {"event": "messages.upsert", "instance": "vault", "data": {"id": "RETRY", "chatPhone": "923001234567", "type": "text", "text": "Jin 5000 x HBL"}}
def down(*a, **k): raise OSError("firestore down")
b.http = down
try: b.handle(ev); assert False, "must raise so the webhook answers 500"
except OSError: pass
b.http = good; b.handle(ev); b.handle(ev); assert bal("HBL") == 995000
# undo list survives two writers: the loser re-reads
n = [0]
def racy(m, u, body=None, headers=None, **k):
    if ":commit" in u and "currentDocument" in body["writes"][0] and "botstate/923" in str(body) and n[0] == 0: n[0] = 1; raise urllib.error.HTTPError(u, 400, "x", {}, io.BytesIO(b"FAILED_PRECONDITION"))
    return good(m, u, body, headers)
b.http = racy; k = len(b.recall("923001234567")); b.remember("923001234567", "expenses", "zz"); assert n == [1] and len(b.recall("923001234567")) == k + 1
# backup file: every collection, app format, no PIN hash, sent once a day at most
b.http = lambda m, u, body=None, headers=None, **k: files.append(body) or {} if u.endswith("/document") else good(m, u, body, headers); files = []
db["settings"] = {"s": {"pinHash": "zzz", "a": "1"}}; b.send_backup("92300"); f = json.loads(__import__("base64").b64decode(files[0]["base64"]))
assert f["app"] == "AK-Vault" and set(f["data"]) == set(b.COLLECTIONS) and "zzz" not in str(f) and {x["id"] for x in f["data"]["accounts"]} == set(db["accounts"])
assert b.claim("cron_x") and not b.claim("cron_x")
print("all checks passed")
