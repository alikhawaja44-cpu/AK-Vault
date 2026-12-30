# How AK Vault is locked

- **One lock:** your email + password (Firebase project **ak-vault**, owner alikhawaja44@gmail.com). There is no PIN.
- **Firestore rules** allow only two users: you and the WhatsApp bot. The Firebase web key in the app is public by design; it opens nothing without a login.
- **Bot secrets** (Gemini key, AK WA key, webhook secret, bot password) live only in Vercel's environment variables.
- **Strangers can't sign up:** Authentication → Settings → User actions → "Enable create (sign-up)" stays off.

```
rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    match /{col}/{id} {
      allow read, write: if col.matches('ak_vault_.*')
        && request.auth != null
        && request.auth.uid in ['YOUR_UID', 'BOT_UID'];
    }
  }
}
```

If you recreate a user in Authentication, its UID changes: put the new one in the rules and Publish.

**Backups:** every Sunday the bot sends the whole vault as a file to your own WhatsApp (`jin backup` sends one now).
Restore it in the app: Settings → Restore backup. Never put a backup in this repository: it is public.

**Forgot the password:** sign-in screen → Forgot password. **Lost phone:** change the password; other devices lose access within an hour.
