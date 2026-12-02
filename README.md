# POS Auto Close

Closes open POS sessions (POS Opening Entries) automatically at a daily cut-off time,
per POS Profile you choose.

## Setup

    bench get-app pos_auto_close   # or it's already in apps/
    bench --site <site> install-app pos_auto_close

Open **POS Auto Close Settings**, add a row per POS Profile with its cut-off time, tick
**Enabled**, save. Make sure the scheduler is on (`bench --site <site> enable-scheduler`).

## What it does

Every 5 minutes it works out the most recent cut-off for each enabled profile (today's if
it has passed, otherwise yesterday's) and closes every open session for that profile that
was opened before it. It builds the POS Closing Entry the same way ERPNext's "Close the
POS" button does, sets each payment's closing amount to the expected amount (opening
balance + takings), and submits it.

Sessions opened *after* the cut-off are left alone until the next day's cut-off. A
session missed while the server was down gets closed on the next run.

Failures (e.g. a validation error on one session) are written to **Error Log** and don't
stop the other sessions closing.

## Caveat

Auto-closing assumes counted cash = expected cash, so the difference is always 0. If a
cashier needs to record a shortage, cancel and amend the closing entry, or close manually
before the cut-off.

## Run it by hand

    bench --site <site> execute pos_auto_close.tasks.close_due_sessions
