"""Owner-controlled local Telegram session. Never deploy on a shared server."""
import argparse
import asyncio
import os
import stat
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path

def secret(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        return getpass(prompt).strip()

def local_session_path():
    if os.name != "nt":
        os.umask(0o077)
    # Keep the database out of the source repository and cloud-synced folders.
    base = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" and os.environ.get("LOCALAPPDATA") else Path.home()
    directory = base / ".berryrcr-local"
    if directory.is_symlink():
        raise RuntimeError("Unsafe session directory")
    directory.mkdir(mode=0o700, exist_ok=True)
    if not directory.is_dir():
        raise RuntimeError("Invalid session directory")
    if os.name != "nt":
        st = directory.stat()
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            raise RuntimeError("Session directory must be private")
    for suffix in (".session", ".session-journal", ".session-wal", ".session-shm"):
        item = directory / ("personal" + suffix)
        if item.is_symlink():
            raise RuntimeError("Unsafe session path")
        if item.exists():
            st = item.stat()
            if not stat.S_ISREG(st.st_mode):
                raise RuntimeError("Invalid session file")
            if os.name != "nt" and (st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077):
                raise RuntimeError("Session file must be private")
    return directory / "personal.session"

async def run(action):
    from telethon import TelegramClient
    from telethon.errors import SessionPasswordNeededError

    session = local_session_path()
    if action != "login" and not session.exists():
        print("NO LOCAL SESSION. Run login first.")
        return 1
    print("Use only your own account on a private, trusted computer.")
    print("Never share the session file, OTP, 2FA password or API hash.")
    if input("Continue on your own device? [y/N]: ").strip().lower() != "y":
        return 1
    api_id = int(input("Your own Telegram API ID (my.telegram.org): "))
    api_hash = secret("Your own API hash: ")
    client = TelegramClient(str(session), api_id, api_hash,
                            receive_updates=False, flood_sleep_threshold=0)
    try:
        await client.connect()
        authorized = await client.is_user_authorized()
        if action == "login" and not authorized:
            phone = secret("Your own Telegram phone number: ")
            sent = await client.send_code_request(phone)
            try:
                await client.sign_in(phone=phone,
                    code=secret("Telegram login code (local only): "),
                    phone_code_hash=sent.phone_code_hash)
            except SessionPasswordNeededError:
                await client.sign_in(password=secret("2FA password (local only): "))
            authorized = await client.is_user_authorized()
        if not authorized:
            print("NOT AUTHORIZED. No active session confirmed.")
            return 1
        me = await client.get_me()
        if not me or getattr(me, "bot", False):
            print("Personal account not confirmed.")
            return 1
        if action == "logout":
            if input("Revoke this local Telegram session? [y/N]: ").strip().lower() != "y":
                return 1
            if not await client.log_out():
                print("Logout not confirmed. Use Telegram Settings > Devices to revoke.")
                return 1
            print("PASS: Local session logged out.")
            return 0
        print(f"PASS: Telegram authorized local account ID {me.id}.")
        print("Session remains on this device only. No Berry RCR server connection.")
        return 0
    finally:
        if client.is_connected():
            await client.disconnect()

def main():
    parser = argparse.ArgumentParser(description="Private local Telegram session utility")
    parser.add_argument("action", choices=("login", "status", "logout"))
    args = parser.parse_args()
    try:
        return asyncio.run(run(args.action))
    except (Exception, KeyboardInterrupt) as exc:
        # Never print credential values, full tracebacks or session contents.
        print("Operation not confirmed:", type(exc).__name__)
        print("Check Telegram Settings > Devices if you need to revoke a session.")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
