# Copyright (c) 2026, Hbs and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from hbs_crm.hbs_crm.services.access_policy import has_cloud_ip_access, is_owner_or_admin as is_cloud_ip_admin


def get_permission_query_conditions(user=None):
	if has_cloud_ip_access(user):
		return ""
	return "1=0"


def has_permission(doc, ptype="read", user=None):
	if not user:
		user = frappe.session.user if frappe.session else "Administrator"
	if is_cloud_ip_admin(user):
		return True
	if ptype == "delete":
		return False
	return has_cloud_ip_access(user)


class HbsCloudIPVendor(Document):
	pass
