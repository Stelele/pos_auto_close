from datetime import datetime, timedelta

import frappe
from erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry import make_closing_entry_from_opening
from frappe.utils import flt, get_time, now_datetime


def close_due_sessions():
	"""Close every open POS session that was opened before its profile's latest cut-off."""
	now = now_datetime()
	settings = frappe.get_cached_doc("POS Auto Close Settings")

	for row in settings.profiles:
		if not row.enabled:
			continue

		cutoff = latest_cutoff(now, row.cutoff_time)
		open_sessions = frappe.get_all(
			"POS Opening Entry",
			filters={
				"pos_profile": row.pos_profile,
				"status": "Open",
				"docstatus": 1,
				"period_start_date": ("<", cutoff),
			},
			pluck="name",
		)

		for name in open_sessions:
			if "pos_outbox" in frappe.get_installed_apps() and not frappe.get_attr(
				"pos_outbox.api.gate.can_close"
			)(name):
				continue
			try:
				close_session(name)
				frappe.db.commit()
			except Exception:
				frappe.db.rollback()
				frappe.log_error(
					title=f"POS Auto Close failed for {name}",
					reference_doctype="POS Opening Entry",
					reference_name=name,
				)


def latest_cutoff(now: datetime, cutoff_time) -> datetime:
	"""Today's cut-off if it has passed, otherwise yesterday's."""
	cutoff = datetime.combine(now.date(), get_time(cutoff_time))
	return cutoff if now >= cutoff else cutoff - timedelta(days=1)


def close_session(opening_entry: str) -> str:
	opening = frappe.get_doc("POS Opening Entry", opening_entry)
	closing = make_closing_entry_from_opening(opening)
	add_opening_balances(closing, opening)

	for row in closing.payment_reconciliation:
		row.closing_amount = row.expected_amount
		row.difference = 0

	closing.flags.ignore_permissions = True
	closing.insert()
	closing.submit()
	return closing.name


def add_opening_balances(closing, opening):
	"""Mirror the POS Closing Entry form: expected = opening float + takings, per mode of payment."""
	rows = {row.mode_of_payment: row for row in closing.payment_reconciliation}
	for balance in opening.balance_details:
		row = rows.get(balance.mode_of_payment)
		if row:
			row.opening_amount = flt(balance.opening_amount)
			row.expected_amount = flt(row.expected_amount) + flt(balance.opening_amount)
		else:
			closing.append(
				"payment_reconciliation",
				{
					"mode_of_payment": balance.mode_of_payment,
					"opening_amount": flt(balance.opening_amount),
					"expected_amount": flt(balance.opening_amount),
				},
			)
