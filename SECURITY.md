# Locking down AK Vault (do this once, ~5 minutes)

Until now the database was open: anyone with the app's public Firebase key could read or delete everything.
Your PIN keeps working the whole time. Once you lock the database (step 4), the app asks for your email + password
once per device, then it's PIN / Face ID as usual.

## 1. Turn on sign-in
Firebase console → project **ak-vault** (owner: alikhawaja44@gmail.com; moved from the old open leanaxis-accounts in Dec 2026) → **Authentication** → Get started → **Email/Password** → Enable → Save.

## 2. Create the users
Authentication → **Users** → **Add user**:
- you: your email + a strong password (this is what you sign in with on each phone/laptop)
- the WhatsApp bot: e.g. `vault-bot@aknubes.com` + a long random password (goes in the bot's `BOT_EMAIL` / `BOT_PASSWORD`)

## 2b. Stop strangers signing up
Authentication → **Settings** → **User actions** → untick **Enable create (sign-up)** → Save.
(The app's key is public, so without this anyone could create an account.)

## 3. Lock the database
Firestore Database → **Rules**. Copy the two **User UID**s from Authentication → Users (your user and the bot), put them in, then **Publish**:

```
rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    // AK Vault: only you and your bot
    match /{col}/{id} {
      allow read, write: if col.matches('ak_vault_.*')
        && request.auth != null
        && request.auth.uid in ['YOUR_UID', 'BOT_UID'];
    }
  }
}
```

⚠️ Before publishing, look at the rules that are there now. If another app (e.g. Faizan/Hassan/Biya Vault) uses this
same Firebase project, its collections need their own `match` block or that app stops working. If the old rules contain
`match /{document=**} { allow read, write: if true; }`, that line is what leaves everything open, so it has to go.

## 4. Check
Open the app: it now asks for your email + password (from step 2). Sign in, then your PIN.
In a private/incognito window, without signing in, you must see only the sign-in screen and no data.
Send `balance` to the bot: it should still answer (that confirms the bot login works).

The old 4-digit PIN hash was readable by anyone while the rules were open, so **change your PIN** after step 3 (Settings → Change PIN).
