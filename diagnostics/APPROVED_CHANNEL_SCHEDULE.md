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
