import frappe
from frappe.utils.password import set_encrypted_password

SETTINGS = "Hbs CRM Settings"


def execute():
	"""Move Tally API keys saved while the fields were plain Data into encrypted Password storage."""
	for fieldname in ("tally_portal_apikey", "tally_portal_apikey_secondary"):
		key = (frappe.db.get_single_value(SETTINGS, fieldname, cache=False) or "").strip()
		if not key or set(key) == {"*"}:
			continue
		set_encrypted_password(SETTINGS, SETTINGS, key, fieldname)
		frappe.db.set_single_value(SETTINGS, fieldname, "*" * len(key), update_modified=False)
