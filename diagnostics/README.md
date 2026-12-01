# Local Telegram authentication diagnostic

This is a standalone, one-time test for your own Telegram account, not a production login endpoint or an active userbot. Run it only on a trusted personal computer.

```sh
python -m pip install telethon==1.36.0
python diagnostics/telegram_otp_check.py
```

Use your own Telegram API credentials from https://my.telegram.org. Enter your own login code and, if prompted, 2FA password locally. No credentials or session are sent to the Promote Auto bot, its server or database. The Telegram client communicates with Telegram directly, uses a memory-only session and attempts to log out when finished. Check Telegram Settings > Devices after testing if logout fails.

Do not deploy as an API handler, request other people's credentials, or share session strings. This diagnostic does not enable OTP collection, userbot account linking, paid plans, or automated promotion. Live login has not been independently verified.

## Optional identity pairing

In the Telegram bot, open Create Userbot > Sambung Akaun. The bot displays your Telegram ID and a one-time pairing code valid for 10 minutes. Run the local diagnostic and choose pairing. Enter the ID and pairing code, then authenticate your own account directly with Telegram. The client sends a single confirmation command to @berryrcr_bot only after verifying the account ID. Check the bot's reply. The temporary Telegram session is logged out afterward.

Pairing records identity confirmation from the same Telegram account, not proof of an ongoing local process or remote session. A user could also manually send the confirmation command. This is not an attestation of client software, an active userbot, or an auto-promote service. No session or Telegram OTP is sent to the bot. Do not paste OTP or 2FA passwords in any chat.
