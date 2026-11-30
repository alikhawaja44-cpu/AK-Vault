# Locking down AK Vault (do this once, ~5 minutes)

Until now the database was open: anyone with the app's public Firebase key could read or delete everything.
v12 adds a real sign-in. Do these steps **in this order** so nothing breaks.

## 1. Turn on sign-in
Firebase console → project **leanaxis-accounts** → **Authentication** → Get started → **Email/Password** → Enable → Save.

## 2. Create the users
Authentication → **Users** → **Add user**:
- you: your email + a strong password (this is what you sign in with on each phone/laptop)
- the WhatsApp bot: e.g. `vault-bot@aknubes.com` + a long random password (goes in the bot's `BOT_EMAIL` / `BOT_PASSWORD`)

## 3. Open the new app and sign in
Sign in once on each device, then your PIN / Face ID works like before. All your old data is there.

## 4. Lock the database
Firestore Database → **Rules**. Put your two emails in, then **Publish**:

```
rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    // AK Vault: only you and your bot
    match /{col}/{id} {
      allow read, write: if col.matches('ak_vault_.*')
        && request.auth != null
        && request.auth.token.email in ['YOUR_EMAIL', 'vault-bot@aknubes.com'];
    }
  }
}
```

⚠️ Before publishing, look at the rules that are there now. If another app (e.g. Faizan/Hassan/Biya Vault) uses this
same Firebase project, its collections need their own `match` block or that app stops working. If the old rules contain
`match /{document=**} { allow read, write: if true; }`, that line is what leaves everything open, so it has to go.

## 5. Check
Open the app in a private/incognito window without signing in: you must see the sign-in screen and no data.
Send `balance` to the bot: it should still answer (that confirms the bot login works).

The old 4-digit PIN hash was readable by anyone while the rules were open, so **change your PIN** after step 4 (Settings → Change PIN).
