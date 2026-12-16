# Copyright (c) 2026, Hbs and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class HbsBillingItem(Document):
	def validate(self):
		for idx, row in enumerate(self.incentive_slabs or [], start=1):
			if flt(row.min_amount) < 0 or flt(row.max_amount) < 0:
				frappe.throw(_("Row {0}: Min/Max Amount cannot be negative.").format(idx))
			if flt(row.max_amount) > 0 and flt(row.min_amount) > flt(row.max_amount):
				frappe.throw(_("Row {0}: Min Amount cannot be greater than Max Amount.").format(idx))
			if flt(row.incentive_amount) < 0:
				frappe.throw(_("Row {0}: Incentive Amount cannot be negative.").format(idx))
