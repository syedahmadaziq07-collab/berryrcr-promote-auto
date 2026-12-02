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


## Persistent local session (experimental)

On your own private computer only, install the pinned Telethon dependency and run:

```sh
python -m pip install telethon==1.45.0
python diagnostics/local_userbot.py login
python diagnostics/local_userbot.py status
python diagnostics/local_userbot.py logout
```

The login command creates a real Telegram session on that device; status checks authorization with Telegram after restarting the script, without requesting a new login code. Logout revokes the local session after confirmation. On Windows, ensure the local application data folder is private to your Windows account. Do not sync, upload, share, or copy the session file; it is sensitive account access material. If the device is lost, revoke the session in Telegram Settings > Devices.

This is a standalone local login utility, not a remote account-linking endpoint, not a background worker, and not an auto-promotion client. The bot's identity confirmation is separate and does not indicate local session availability. Live authentication has not been tested; use only your own account. No credentials, session files, or private account data are transmitted to Berry RCR.
