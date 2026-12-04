# Copyright (c) 2026, Hbs and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.custom.doctype.property_setter.property_setter import make_property_setter


class HbsCRMSettings(Document):
	def on_update(self):
		self.sync_outstanding_statuses()
		self.sync_cloud_ip_user_roles()

	def sync_cloud_ip_user_roles(self):
		role_name = "Cloud IP User"
		if not frappe.db.exists("Role", role_name):
			frappe.get_doc({"doctype": "Role", "role_name": role_name, "desk_access": 1}).insert(
				ignore_permissions=True
			)
		allowed = {row.user for row in (self.get("cloud_ip_allowed_users") or []) if row.user}
		current = set(
			frappe.get_all("Has Role", filters={"role": role_name, "parenttype": "User"}, pluck="parent")
		)
		for user in allowed - current:
			if frappe.db.exists("User", user):
				frappe.get_doc("User", user).add_roles(role_name)
		for user in current - allowed:
			if frappe.db.exists("User", user):
				frappe.get_doc("User", user).remove_roles(role_name)

	def sync_outstanding_statuses(self):
		options = [""]
		if hasattr(self, "outstanding_statuses") and self.outstanding_statuses:
			for row in self.outstanding_statuses:
				s = (row.status_name or "").strip()
				if s and s not in options:
					options.append(s)

		if "Payment Received" not in options:
			options.append("Payment Received")

		opts_str = "\n".join(options)
		make_property_setter(
			"Hbs Outstanding",
			"payment_status",
			"options",
			opts_str,
			"Text",
			for_doctype=False,
			validate_fields_for_doctype=False,
			is_system_generated=True,
		)
		frappe.clear_cache(doctype="Hbs Outstanding")
