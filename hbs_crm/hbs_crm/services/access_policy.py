"""Centralized access control policy for HBS CRM DocTypes, Reports, and Pages."""

import frappe


ADMIN_ROLE_NAMES = frozenset(
	{"System Manager", "Administrator", "HBS Admin", "hbs admin", "Owner", "owner", "Hbs Owner"}
)


def _current_user(user: str | None = None) -> str:
	return user or (frappe.session.user if frappe.session else "Administrator")


def is_owner_or_admin(user: str | None = None) -> bool:
	"""True if user is Administrator/System, has System Manager role, or is Owner in Hbs User Hierarchy."""
	resolved = _current_user(user)
	if resolved in ("Administrator", "System"):
		return True
	if "System Manager" in frappe.get_roles(resolved):
		return True
	role_type = frappe.db.get_value("Hbs User Hierarchy", {"user": resolved}, "role_type")
	return role_type == "Owner"


def is_admin_or_manager(user: str | None = None) -> bool:
	"""True if user is Admin, Owner, Manager in Hbs User Hierarchy, or Default Lead Owner."""
	resolved = _current_user(user)
	if not resolved or resolved in ("Administrator", "admin", "System"):
		return True
	user_roles = frappe.get_roles(resolved) if hasattr(frappe, "get_roles") else []
	if any(r in ADMIN_ROLE_NAMES for r in user_roles):
		return True
	role_type = frappe.db.get_value("Hbs User Hierarchy", {"user": resolved}, "role_type")
	if role_type in ("Owner", "Manager"):
		return True
	default_owner = frappe.db.get_single_value("Hbs CRM Settings", "default_lead_owner")
	return bool(default_owner and default_owner == resolved)


def has_cloud_ip_access(user: str | None = None) -> bool:
	"""True if user is Owner/Admin or explicitly listed in Hbs CRM Settings -> Cloud IP Allowed Users."""
	resolved = _current_user(user)
	if is_owner_or_admin(resolved):
		return True
	return bool(
		frappe.db.exists(
			"Hbs Cloud IP User",
			{"parent": "Hbs CRM Settings", "parenttype": "Hbs CRM Settings", "user": resolved},
		)
	)
