# AK Vault WhatsApp bot

Start every message with **JIN** (anything else on the number is ignored). The entry lands in AK Vault (balance adjusted, tagged `whatsapp`).

| You send | Result |
|---|---|
| `jin 1500 petrol HBL` | Expense, Fuel, from HBL |
| `jin set HBL 150000, Meezan 40k` | Sets account balances (one or many); `jin undo` puts them back |
| `+80000 salary Meezan` | Income, Salary, into Meezan |
| Payment screenshot (JazzCash, Easypaisa, bank app) | Gemini reads the amount, merchant, date and account |
| Receipt PDF or voice note | Same |
| `jin balance` / `jin today` / `jin month` / `jin bills` / `jin undo` / `jin help` | Balances, this month's summary, what's due in 7 days, remove the last entry |

Only numbers in `ALLOWED_NUMBERS` can write. Webhook retries can't double-book (one doc per WhatsApp message).

## Deploy on jin (Coolify)

1. **AK WA**: create a new instance named `vault`, scan the QR with the bot's WhatsApp number.
2. **Coolify** → New Resource → this repo → Build pack *Dockerfile*, Base directory `/bot`, port `8080`, map to `127.0.0.1:3040`.
3. **Env vars**:
   ```
   FIREBASE_API_KEY=<apiKey from the app's Firebase config>
   AKWA_URL=https://wa.aknubes.com
   AKWA_API_KEY=<the vault instance token>
   AKWA_INSTANCE=vault
   WEBHOOK_SECRET=<any 32 random chars>
   ALLOWED_NUMBERS=92300XXXXXXX        # your personal number, digits only, comma-separate more
   GEMINI_API_KEY=<your free Gemini key>
   DEFAULT_ACCOUNT=HBL                 # used when a message names no account
   BOT_EMAIL=vault-bot@aknubes.com     # the bot's Firebase user (see ../SECURITY.md)
   BOT_PASSWORD=<its password>
   ```
4. **Cloudflare tunnel**: public hostname `vault-bot.aknubes.com` → `http://localhost:3040`.
5. **AK WA webhook** for instance `vault`: URL `https://vault-bot.aknubes.com/`, secret = `WEBHOOK_SECRET`, event `messages.upsert`.
6. Send `help` to the bot number from your phone.

Test locally: `python3 test_bot.py`.

## Ask it anything
Any `jin` message that isn't a new entry goes to the assistant (needs `GEMINI_API_KEY`). It answers from your live vault data (accounts, debts, budgets, bills, last 2 months of entries) and can:
open an account (`jin open a NayaPay account with 2000`), rename one, set a balance, and remember things you teach it (`jin remember my salary comes on the 1st`).
It keeps your last 6 exchanges so follow-ups work ("and yesterday?"). Memory lives in `ak_vault_botstate/chat_<number>`. `jin undo` removes a just-opened account.
Without AI it still understands plain questions like "how much do I owe", "aaj kitna kharcha", "statement".

## Currencies & crypto
Accounts can hold any currency or coin (JPY cash, USD, AED, USDT/BTC on Binance). Balances stay in that currency; totals use live rates
(open.er-api.com for currencies, CoinGecko for coins — both free, no key). Examples: `jin I have 40,000 yen at home, add it as cash`,
`jin Home Cash is in yen`, `jin 100 USDT Binance to HBL`, `jin $20 Netflix HBL` (books the rupee amount). Optional env: `BASE_CURRENCY` (default PKR).

## Nightly report
Every night at 9 pm (PKT) Vercel Cron calls `/cron` and the bot WhatsApps you today's spending, the month total and anything due tomorrow.
Optional env: `REPORT_TO` (number to send it to; default = your first 92… number in `ALLOWED_NUMBERS`; set it if yours is a LID), `CRON_SECRET`.

## Housekeeping
- Each message leaves a small claim doc in `ak_vault_botstate` with `expireAt` (7 days). To auto-delete them: Firebase console → Firestore → TTL → add policy, collection `ak_vault_botstate`, field `expireAt`.
- Using AK WA's **Bot Hub** webhook bot instead of the instance webhook? Its secret must equal `WEBHOOK_SECRET`.
- Overdrawn account: `jin set HBL -5000`.

## Budget warnings
After a WhatsApp expense, the reply warns when that category passes 80% of its monthly budget.
