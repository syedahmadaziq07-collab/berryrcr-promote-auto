# Deploy ke Vercel — Promote Auto Bot

## Perbezaan dengan Northflank / Server Biasa

| Perkara | Server biasa (bot/main.py) | Vercel (api/index.py) |
|---------|---------------------------|----------------------|
| Telegram updates | Polling / getUpdates | **Webhook** |
| Promote berkala | APScheduler (proses hidup 24/7) | **Vercel Cron** setiap 5 minit |
| Entry point | `cd bot && python main.py` | `api/index.py` (FastAPI) |
| `bot/main.py` | ✅ Masih berfungsi | ❌ Tidak dijalankan |

> `bot/main.py` **tidak disentuh** — ia masih boleh run secara penuh di Northflank atau mana-mana server biasa.

---

## Environment Variables (Vercel)

Pergi ke **Vercel Dashboard → Project → Settings → Environment Variables** dan tambah:

```
BOT_TOKEN=<token dari @BotFather>
API_ID=<dari my.telegram.org>
API_HASH=<dari my.telegram.org>
ADMIN_ID=<Telegram user ID anda>

SUPABASE_URL=<https://xxxx.supabase.co>
SUPABASE_KEY=<service_role key>

TELEGRAM_WEBHOOK_SECRET=<string rawak panjang, min 12 huruf>
ADMIN_WEBHOOK_SETUP_SECRET=<string rawak lain untuk endpoint admin>
CRON_SECRET=<string rawak untuk Vercel Cron auth>

VERCEL_PUBLIC_URL=https://nama-project.vercel.app

SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=<emel gmail>
SMTP_PASSWORD=<App Password gmail>
SMTP_FROM=<nama dan emel>

VERCEL=1
```

> **VERCEL=1** diperlukan supaya bot tahu ia sedang run dalam Vercel mode — APScheduler tidak akan distart, cron endpoint yang mengendalikan kitaran berkala.

---

## Langkah Deploy

### 1. Import repo ke Vercel

- Pergi ke [vercel.com/new](https://vercel.com/new)
- Import repo `berryrcr-promote-auto`
- **Root Directory**: biarkan sebagai repo root (bukan `/bot`)
- **Framework**: Pilih `Other`

### 2. Add Environment Variables

Ikut senarai dalam bahagian di atas. Tambah semua sebelum deploy.

### 3. Deploy

Klik **Deploy**. Vercel akan detect `api/index.py` secara automatik.

### 4. Verify deployment

Buka browser ke:
```
https://nama-project.vercel.app/api/health
```

Respons dijangka:
```json
{"status": "healthy", "timestamp": "..."}
```

### 5. Set Telegram webhook

Hantar request POST dengan header `x-admin-secret`:

```bash
curl -X POST https://nama-project.vercel.app/api/admin/set-webhook \
  -H "x-admin-secret: <ADMIN_WEBHOOK_SETUP_SECRET anda>"
```

Respons berjaya:
```json
{"ok": true, "webhook_url": "https://nama-project.vercel.app/api/telegram/webhook"}
```

### 6. Verify webhook Telegram

```bash
curl https://api.telegram.org/bot<BOT_TOKEN>/getWebhookInfo
```

Semak `url` dalam respons menunjuk ke Vercel deployment anda.

### 7. Test bot

Hantar `/start` kepada bot anda di Telegram. Bot patut reply.

---

## Migration Database (jika belum buat)

Jika ini deployment pertama, jalankan SQL dalam **Supabase Dashboard → SQL Editor**:

```sql
-- Jalankan keseluruhan bot/setup_tables.sql
-- (termasuk migration last_promote_at dan next_promote_at di bahagian bawah)
```

Migration penting untuk cron tracking:
```sql
ALTER TABLE promo_settings ADD COLUMN IF NOT EXISTS last_promote_at TIMESTAMPTZ;
ALTER TABLE promo_settings ADD COLUMN IF NOT EXISTS next_promote_at TIMESTAMPTZ;
```

---

## Using UptimeRobot Instead of Vercel Cron

Vercel Hobby plan hanya benarkan cron sekali sehari. Guna UptimeRobot sebagai pengganti:

1. Log masuk ke [uptimerobot.com](https://uptimerobot.com) dan buat monitor baru
2. **Monitor Type**: HTTP(s)
3. **Friendly Name**: Promote Auto Cron
4. **URL**:
   ```
   https://nama-project.vercel.app/api/cron/promote?secret=CRON_SECRET_ANDA
   ```
   Gantikan `CRON_SECRET_ANDA` dengan nilai sebenar dari Vercel Environment Variables.
5. **Monitoring Interval**: 5 minutes
6. **Expected HTTP Status**: 200

> ⚠️ **Jangan share URL ini** — ia mengandungi secret dalam query string.
> Tukar `CRON_SECRET` dan URL monitor jika URL bocor.

### Cara alternatif (dengan header — untuk tools yang sokong custom headers)

```
GET https://nama-project.vercel.app/api/cron/promote
Authorization: Bearer <CRON_SECRET>
```

---

## Bagaimana Cron Berfungsi

1. Vercel memanggil `GET /api/cron/promote` setiap **5 minit** (UTC)
2. Endpoint query Supabase untuk semua promo `is_running=True`
3. Untuk setiap user, semak: `last_promote_at + delay_minutes ≤ sekarang`
4. Jika ya, jalankan promote dan update `last_promote_at`
5. Jika tidak, langkau (belum sampai masa)

> Delay minimum dikekalkan pada **5 minit** (`MIN_DELAY_MINUTES` dalam config.py).

---

## Rollback ke Northflank / Server Biasa

1. Unset webhook Telegram:
   ```bash
   curl https://api.telegram.org/bot<BOT_TOKEN>/deleteWebhook
   ```
2. Run bot seperti biasa:
   ```bash
   cd bot && python main.py
   ```
3. Bot akan kembali ke polling mode dengan APScheduler.

---

## Endpoints Ringkasan

| Endpoint | Method | Keterangan |
|----------|--------|------------|
| `/` | GET | Status deployment |
| `/api/health` | GET | Health check |
| `/api/telegram/webhook` | POST | Terima update Telegram |
| `/api/admin/set-webhook` | POST | Set webhook URL (header: `x-admin-secret`) |
| `/api/cron/promote` | GET | Vercel Cron — jalankan promote berkala |
