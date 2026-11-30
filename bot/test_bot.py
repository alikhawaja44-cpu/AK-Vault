import hashlib, hmac, json, os, threading, time, urllib.request
os.environ.update(WEBHOOK_SECRET="s3cret", ALLOWED_NUMBERS="923001234567", FIREBASE_API_KEY="k", AKWA_INSTANCE="vault")
import bot

calls = []
DOC = {"name": "x/ak_vault_expenses/wa", "updateTime": "t1", "fields": {"amount": {"doubleValue": 1500}, "accountId": {"stringValue": "a1"}}}
ACCS = {"documents": [{"name": "x/ak_vault_accounts/a1", "fields": {"name": {"stringValue": "HBL"}, "balance": {"integerValue": "10000"}}},
                      {"name": "x/ak_vault_accounts/a2", "fields": {"name": {"stringValue": "JazzCash"}, "balance": {"doubleValue": 500}}}]}


def fake(method, url, body=None, headers=None, raw=False, timeout=60):
    calls.append((method, url, body))
    return ACCS if "ak_vault_accounts?" in url else DOC if method == "GET" and "/ak_vault_expenses/wa_" in url else {}


bot.http = fake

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
assert w[0]["currentDocument"] == {"updateTime": "t1"} and w[1]["transform"]["fieldTransforms"][0]["increment"] == {"doubleValue": 1500.0}
# bills lists due recurring + debts
bot.fs_list = lambda c: [{"name": "Rent", "amount": 45000, "nextDate": "2000-01-01", "type": "expense"}] if c == "recurring" else [{"person": "Bilal", "amount": 500, "type": "owes_me", "dueDate": "2000-01-02"}]
out = bot.command("x", "bills")
assert "Rent" in out and "Collect from Bilal" in out and "⚠️" in out, out
print("all checks passed")
