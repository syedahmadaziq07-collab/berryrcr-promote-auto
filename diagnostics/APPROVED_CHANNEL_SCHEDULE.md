# Approved channel scheduling — draft, not live

This module is a separate one-time announcement scheduler for a channel the customer owns. It requires an official bot with channel posting permission. It does not collect Telegram OTPs, personal sessions, or passwords. It does not implement recurring advertisements or posting into third-party groups.

The service and offline tests are implemented, but are not wired into production. The store interface must be implemented with durable, atomic pending insert and claim, an owner-level outstanding-job limit, cancellation before claim, and terminal outcomes without automatic resend. Never treat a timeout as proof a message was not delivered.

Before enabling customer scheduling:
- implement and test the persistent store, including concurrent claims and owner isolation;
- add customer preview, explicit confirmation and cancel UI;
- wire a protected cron worker, and verify a single scheduled message in a consenting test channel;
- confirm runtime schedule and operational limits, and keep remote-session worker disabled;
- only after actual delivered service has passed end-to-end testing, review billing descriptions and purchase transaction separately.

Offline test command: python -m unittest discover -s tests -p test_approved_channel_post.py

No production schema, scheduler activation, paid checkout, or live sends are included.

## Customer menu integration (draft)

Start Promote now routes to a one-time announcement wizard when `APPROVED_CHANNEL_UI_ENABLED=true`. Until `APPROVED_CHANNEL_WORKER_ENABLED=true`, only ADMIN_ID may use the wizard. Both flags are off by default and must not be enabled for paying customers before end-to-end testing. Select a saved channel, enter the date/time in MYT, inspect the complete saved draft and confirm. The server binds confirmation to a nonce, owner, channel ID, scheduled time and exact draft hash. If the draft changes, confirmation fails. FSM stores metadata only. A pending job can be cancelled through the owner-scoped callback. Existing legacy promotion stays disabled. No remote session, recurring broadcast, or paid checkout is enabled.

The separate production table was created and verified empty during the prior step; the worker is not wired yet. The menu integration is still on this draft branch, not production. Do not flip either flag yet.
