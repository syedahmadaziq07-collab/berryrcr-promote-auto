"""Local, one-time authentication diagnostic. No bot, network service or session export.
Run on a trusted computer: python -m pip install telethon==1.36.0
Then: python telegram_otp_check.py
"""
import asyncio
from getpass import getpass


async def check_login(client, phone, read_secret, needs_password, expected_id=None, pairing_code=None):
    try:
        await client.connect()
        sent = await client.send_code_request(phone)
        code = read_secret('Kod login Telegram (input tersembunyi): ').strip()
        try:
            try:
                await client.sign_in(phone=phone, code=code,
                                     phone_code_hash=sent.phone_code_hash)
            except needs_password:
                del code
                code = None
                await client.sign_in(password=read_secret('Password 2FA: '))
        finally:
            code = None
        if not await client.is_user_authorized():
            raise RuntimeError('Authentication not confirmed')
        print('PASS: Telegram menerima pengesahan akaun.')
        if pairing_code:
            account = await client.get_me()
            if account.id != expected_id:
                raise RuntimeError('Wrong Telegram account')
            await client.send_message('@berryrcr_bot', '/link_confirm ' + pairing_code)
            print('Pengesahan dihantar. Semak mesej balasan bot; penghantaran bukan bukti penerimaan.')
    finally:
        try:
            if client.is_connected() and await client.is_user_authorized():
                await client.log_out()
                print('Sesi ujian ditamatkan.')
        finally:
            if client.is_connected():
                await client.disconnect()


async def main():
    from telethon import TelegramClient
    from telethon.sessions import MemorySession
    from telethon.errors import SessionPasswordNeededError
    print('Ujian akaun sendiri sahaja. Jangan jalankan pada komputer awam.')
    api_id = int(input('API ID milik anda (my.telegram.org): ').strip())
    api_hash = getpass('API hash milik anda: ').strip()
    phone = getpass('Nombor Telegram sendiri (+60...): ').strip()
    expected_id = None
    pairing_code = None
    if input('Sahkan pairing dengan Promote Auto? (y/N): ').strip().lower() == 'y':
        expected_id = int(input('ID Telegram daripada bot: ').strip())
        pairing_code = getpass('Kod pairing 32 aksara daripada bot (bukan OTP): ').strip().lower()
        if len(pairing_code) != 32 or any(c not in '0123456789abcdef' for c in pairing_code):
            raise ValueError('Invalid pairing code')
    client = TelegramClient(MemorySession(), api_id, api_hash,
                            receive_updates=False, flood_sleep_threshold=0)
    await check_login(client, phone, getpass, SessionPasswordNeededError, expected_id, pairing_code)


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except (Exception, KeyboardInterrupt) as exc:
        print('Ujian tidak selesai:', type(exc).__name__)
        print('Jika sesi belum ditamatkan, semak Telegram Settings > Devices.')
