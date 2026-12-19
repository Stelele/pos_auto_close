"""Auto-close of open POS sessions at a per-profile daily cut-off.

The integration tests run on the erpnext `_Test` fixtures and self-skip where they are
missing. `close_due_sessions` commits per session, so every test strips what it committed.
"""

import random
import unittest
from datetime import datetime, time
from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_to_date, now_datetime

from pos_auto_close.tasks import close_due_sessions, latest_cutoff

COMPANY = "_Test Company"


class TestLatestCutoff(UnitTestCase):
	def test_today_once_cutoff_has_passed(self):
		self.assertEqual(
			latest_cutoff(datetime(2026, 12, 2, 22, 5), "22:00:00"), datetime(2026, 12, 2, 22, 0)
		)

	def test_yesterday_before_cutoff(self):
		self.assertEqual(
			latest_cutoff(datetime(2026, 12, 2, 9, 0), time(22, 0)), datetime(2026, 12, 1, 22, 0)
		)


class TestCloseDueSessions(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("Company", COMPANY):
			raise unittest.SkipTest("requires the erpnext _Test company fixtures")

	def setUp(self):
		super().setUp()
		suffix = random.randint(100000, 999999)
		self.cashier = create_user(f"pos_autoclose{suffix}@example.com", "Accounts User").name
		self.profile = self.create_profile(f"ZAUTOCLOSE Profile {suffix}")
		frappe.db.commit()
		self.addCleanup(self.cleanup)

	def cleanup(self):
		frappe.db.rollback()
		for doctype in ("POS Closing Entry", "POS Opening Entry"):
			for name in frappe.get_all(doctype, {"pos_profile": self.profile}, pluck="name"):
				doc = frappe.get_doc(doctype, name)
				if doc.docstatus == 1:
					doc.cancel()
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
		settings = frappe.get_doc("POS Auto Close Settings")
		settings.profiles = [r for r in settings.profiles if r.pos_profile != self.profile]
		settings.save(ignore_permissions=True)
		frappe.delete_doc("POS Profile", self.profile, ignore_permissions=True, force=True)
		frappe.delete_doc("User", self.cashier, ignore_permissions=True, force=True)
		frappe.db.commit()

	def create_profile(self, name):
		return (
			frappe.get_doc(
				{
					"doctype": "POS Profile",
					"name": name,
					"company": COMPANY,
					"warehouse": "Stores - _TC",
					"currency": frappe.db.get_value("Company", COMPANY, "default_currency"),
					"selling_price_list": "Standard Selling",
					"write_off_account": "_Test Write Off - _TC",
					"write_off_cost_center": "_Test Cost Center - _TC",
					"applicable_for_users": [{"user": self.cashier}],
					"payments": [{"default": 1, "mode_of_payment": "Cash"}],
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def open_session(self, started):
		poe = frappe.new_doc("POS Opening Entry")
		poe.pos_profile = self.profile
		poe.user = self.cashier
		poe.company = COMPANY
		poe.period_start_date = started
		poe.append("balance_details", {"mode_of_payment": "Cash", "opening_amount": 50})
		poe.insert(ignore_permissions=True)
		poe.submit()
		frappe.db.commit()
		return poe.name

	def configure(self, cutoff, enabled=1):
		settings = frappe.get_doc("POS Auto Close Settings")
		settings.append("profiles", {"pos_profile": self.profile, "cutoff_time": cutoff, "enabled": enabled})
		settings.save(ignore_permissions=True)
		frappe.db.commit()

	def test_closes_session_opened_before_cutoff(self):
		opening = self.open_session(add_to_date(now_datetime(), hours=-2))
		self.configure(add_to_date(now_datetime(), hours=-1).strftime("%H:%M:%S"))

		# Under frappe.in_test, ERPNext consolidates *every* unconsolidated POS invoice on the
		# site when a session has none; keep other tests' leftovers out of this one.
		with patch(
			"erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log.get_all_unconsolidated_invoices",
			return_value=[],
		):
			close_due_sessions()

		self.assertEqual(frappe.db.get_value("POS Opening Entry", opening, "status"), "Closed")
		closing = frappe.get_doc("POS Closing Entry", {"pos_opening_entry": opening})
		self.assertEqual(closing.docstatus, 1)
		cash = closing.payment_reconciliation[0]
		self.assertEqual((cash.opening_amount, cash.expected_amount, cash.closing_amount), (50, 50, 50))

	def test_leaves_session_opened_after_cutoff(self):
		self.configure(add_to_date(now_datetime(), hours=-1).strftime("%H:%M:%S"))
		opening = self.open_session(add_to_date(now_datetime(), minutes=-5))

		close_due_sessions()

		self.assertEqual(frappe.db.get_value("POS Opening Entry", opening, "status"), "Open")

	def test_ignores_disabled_profile(self):
		opening = self.open_session(add_to_date(now_datetime(), hours=-2))
		self.configure(add_to_date(now_datetime(), hours=-1).strftime("%H:%M:%S"), enabled=0)

		close_due_sessions()

		self.assertEqual(frappe.db.get_value("POS Opening Entry", opening, "status"), "Open")

	def test_skips_session_blocked_by_outbox(self):
		opening = self.open_session(add_to_date(now_datetime(), hours=-2))
		self.configure(add_to_date(now_datetime(), hours=-1).strftime("%H:%M:%S"))
		error_logs_before = frappe.db.count("Error Log")

		with (
			patch("pos_outbox.api.gate.can_close", return_value=False) as can_close,
			patch(
				"erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log.get_all_unconsolidated_invoices",
				return_value=[],
			),
		):
			close_due_sessions()

		can_close.assert_called_once_with(opening)
		self.assertEqual(frappe.db.get_value("POS Opening Entry", opening, "status"), "Open")
		self.assertEqual(
			frappe.db.count("POS Closing Entry", {"pos_opening_entry": opening}), 0
		)
		self.assertEqual(
			frappe.db.count("Error Log", {"reference_name": opening}), 0
		)
		self.assertEqual(frappe.db.count("Error Log"), error_logs_before)
