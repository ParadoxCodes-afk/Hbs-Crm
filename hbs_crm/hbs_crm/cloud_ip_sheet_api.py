import frappe
from frappe import _
from frappe.utils import cint, cstr
from hbs_crm.hbs_crm.doctype.hbs_cloud_ip.hbs_cloud_ip import has_cloud_ip_access, parse_ram_gb


EDITABLE_FIELDS = {
	"ip", "server_name", "company_name", "no_of_users",
	"total_ram", "extra_ram", "contact_name", "number", "mail_id",
}


@frappe.whitelist()
def get_cloud_ip_sheet_data(search=None, ip_filter=None, vendor_filter=None):
	"""Return all Cloud IP rows, IP Master options, and summary totals for authorized users."""
	if not has_cloud_ip_access():
		frappe.throw(_("You are not authorized to view the Cloud IP Sheet."), frappe.PermissionError)

	conds = ["1=1"]
	params = []

	if ip_filter:
		conds.append("c.ip = %s")
		params.append(ip_filter)
	if vendor_filter:
		conds.append("c.vendor = %s")
		params.append(vendor_filter)
	if search and cstr(search).strip():
		like = f"%{cstr(search).strip()}%"
		conds.append(
			"("
			"COALESCE(c.ip, '') LIKE %s OR "
			"COALESCE(c.vendor, '') LIKE %s OR "
			"COALESCE(c.server_name, '') LIKE %s OR "
			"COALESCE(c.company_name, '') LIKE %s OR "
			"COALESCE(c.acronis, '') LIKE %s OR "
			"COALESCE(c.contact_name, '') LIKE %s OR "
			"COALESCE(c.number, '') LIKE %s OR "
			"COALESCE(c.mail_id, '') LIKE %s"
			")"
		)
		params.extend([like] * 8)

	where_sql = " AND ".join(conds)
	rows = frappe.db.sql(
		f"""
		SELECT
			c.name, c.ip, c.vendor, c.server_name, c.company_name,
			c.no_of_users, c.total_ram, c.extra_ram, c.acronis,
			COALESCE(c.used_ram, 0) AS used_ram,
			COALESCE(c.pending_ram, 0) AS pending_ram,
			c.contact_name, c.number, c.mail_id, c.modified
		FROM `tabHbs Cloud IP` c
		WHERE {where_sql}
		ORDER BY c.ip ASC, c.company_name ASC
		""",
		tuple(params),
		as_dict=True,
	)

	masters = frappe.db.sql(
		"SELECT name, ip, vendor, acronis FROM `tabHbs Cloud IP Master` ORDER BY ip ASC",
		as_dict=True,
	)
	vendors = sorted({m.vendor for m in masters if m.vendor})
	unique_ips = len({r.ip for r in rows if r.ip})
	total_users = sum(
		cint(r.no_of_users)
		for r in rows
		if cstr(r.no_of_users or "").strip().lower() != "terminated"
	)
	total_ram_allocated = round(sum(parse_ram_gb(r.total_ram) + parse_ram_gb(r.extra_ram) for r in rows), 2)

	return {
		"rows": rows,
		"masters": masters,
		"vendors": vendors,
		"summary": {
			"unique_ips": unique_ips,
			"total_clients": len(rows),
			"total_users": total_users,
			"total_ram_allocated": total_ram_allocated,
		},
	}


@frappe.whitelist()
def save_cloud_ip_cell(name, fieldname, value):
	"""Inline-update a single field on Hbs Cloud IP, triggering validation & change log."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)
	if fieldname not in EDITABLE_FIELDS:
		frappe.throw(_("Field {0} is not editable inline.").format(fieldname))

	doc = frappe.get_doc("Hbs Cloud IP", name)
	if fieldname == "no_of_users":
		raw_users = cstr(value or "").strip()
		value = "Terminated" if raw_users.lower() == "terminated" else cstr(cint(raw_users or 0))
	else:
		value = cstr(value or "").strip()

	if cstr(getattr(doc, fieldname, "") or "") == cstr(value):
		return {"status": "unchanged", "vendor": doc.vendor, "acronis": doc.acronis}

	setattr(doc, fieldname, value)
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	doc.reload()
	return {
		"status": "updated",
		"name": doc.name,
		"vendor": doc.vendor,
		"acronis": doc.acronis,
		"used_ram": doc.used_ram,
		"pending_ram": doc.pending_ram,
	}


@frappe.whitelist()
def create_cloud_ip_row(data):
	"""Create a new Hbs Cloud IP row from the Excel Sheet page."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	import json
	payload = json.loads(data) if isinstance(data, str) else dict(data or {})
	ip_val = cstr(payload.get("ip") or "").strip()
	company_val = cstr(payload.get("company_name") or "").strip()
	if not ip_val or not company_val:
		frappe.throw(_("IP and Company Name are required."))

	if not frappe.db.exists("Hbs Cloud IP Master", ip_val):
		frappe.get_doc({
			"doctype": "Hbs Cloud IP Master",
			"ip": ip_val,
			"vendor": cstr(payload.get("vendor") or "").strip(),
			"acronis": cstr(payload.get("acronis") or "").strip(),
		}).insert(ignore_permissions=True)

	raw_users = cstr(payload.get("no_of_users") or "").strip()
	no_of_users_val = "Terminated" if raw_users.lower() == "terminated" else cstr(cint(raw_users or 0))

	doc = frappe.get_doc({
		"doctype": "Hbs Cloud IP",
		"ip": ip_val,
		"server_name": cstr(payload.get("server_name") or "").strip(),
		"company_name": company_val,
		"no_of_users": no_of_users_val,
		"total_ram": cstr(payload.get("total_ram") or "").strip(),
		"extra_ram": cstr(payload.get("extra_ram") or "").strip(),
		"contact_name": cstr(payload.get("contact_name") or "").strip(),
		"number": cstr(payload.get("number") or "").strip(),
		"mail_id": cstr(payload.get("mail_id") or "").strip(),
	})
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	return {"status": "created", "name": doc.name}
