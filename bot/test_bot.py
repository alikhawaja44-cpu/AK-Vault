import hashlib, hmac, json, os, threading, time, urllib.request
os.environ.update(WEBHOOK_SECRET="s3cret", ALLOWED_NUMBERS="923001234567", FIREBASE_API_KEY="k", AKWA_INSTANCE="vault")
import bot

calls = []
DOC = {"name": "x/ak_vault_expenses/wa", "updateTime": "t1", "fields": {"amount": {"doubleValue": 1500}, "accountId": {"stringValue": "a1"}}}
ACCS = {"documents": [{"name": "x/ak_vault_accounts/a1", "fields": {"name": {"stringValue": "HBL"}, "balance": {"integerValue": "10000"}}},
                      {"name": "x/ak_vault_accounts/a2", "fields": {"name": {"stringValue": "JazzCash"}, "balance": {"doubleValue": 500}}}]}


STATE = {}
def fake(method, url, body=None, headers=None, raw=False, timeout=60):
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
assert w[0]["currentDocument"] == {"updateTime": "t1"} and "ak_vault_botstate/" in w[1]["delete"] and w[2]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": 1500.0}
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
assert w[2]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": 3000.0} and w[4]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": 3000.0}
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
assert {x["update"]["name"].rsplit("/", 1)[1]: x["update"]["fields"]["balance"]["doubleValue"] for x in w if "update" in x} == {"a1": 10000.0, "a2": 500.0} and "botstate" in w[-1]["delete"], w
calls.clear(); post({**msg, "data": {**msg["data"], "id": "J3", "text": "jin 100 tea HBL"}}); time.sleep(0.4)
assert any("ak_vault_expenses/" in b["writes"][0].get("update", {}).get("name", "") for m, u, b in calls if u.endswith(":commit?key=k")), "jin expense should save"
print("all checks passed")
