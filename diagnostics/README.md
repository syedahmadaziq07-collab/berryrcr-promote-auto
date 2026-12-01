# Local Telegram authentication diagnostic

This is a standalone, one-time test for your own Telegram account, not a production login endpoint or an active userbot. Run it only on a trusted personal computer.

```sh
python -m pip install telethon==1.36.0
python diagnostics/telegram_otp_check.py
```

Use your own Telegram API credentials from https://my.telegram.org. Enter your own login code and, if prompted, 2FA password locally. No credentials or session are sent to the Promote Auto bot, its server or database. The Telegram client communicates with Telegram directly, uses a memory-only session and attempts to log out when finished. Check Telegram Settings > Devices after testing if logout fails.

Do not deploy as an API handler, request other people's credentials, or share session strings. This diagnostic does not enable OTP collection, userbot account linking, paid plans, or automated promotion. Live login has not been independently verified.
