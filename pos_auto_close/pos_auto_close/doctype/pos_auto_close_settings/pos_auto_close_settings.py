import frappe
from frappe import _
from frappe.model.document import Document


class POSAutoCloseSettings(Document):
	def validate(self):
		seen = set()
		for row in self.profiles:
			if row.pos_profile in seen:
				frappe.throw(_("Row {0}: POS Profile {1} is listed twice").format(row.idx, row.pos_profile))
			seen.add(row.pos_profile)
