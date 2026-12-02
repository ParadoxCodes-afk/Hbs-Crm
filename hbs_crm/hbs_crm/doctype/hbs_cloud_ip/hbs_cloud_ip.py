# Copyright (c) 2026, Hbs and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr, escape_html, flt, now_datetime
from hbs_crm.hbs_crm.domain.cloud_ip import compute_field_diffs, compute_ram_summary, parse_ram_gb
from hbs_crm.hbs_crm.services.access_policy import has_cloud_ip_access, is_owner_or_admin as is_cloud_ip_admin
from hbs_crm.hbs_crm.services.tabular_reader import extract_row_value, read_excel_or_csv_rows


def recalculate_ip_master_ram(ip_name):
	"""Recompute Used RAM & Pending RAM on IP Master and sync to all linked Hbs Cloud IP rows."""
	if not ip_name or not frappe.db.exists("Hbs Cloud IP Master", ip_name):
		return 0.0, 0.0
	master_total = flt(frappe.db.get_value("Hbs Cloud IP Master", ip_name, "total_ram") or 0)
	clients = frappe.db.get_all("Hbs Cloud IP", filters={"ip": ip_name}, fields=["name", "no_of_users", "extra_ram", "status"])
	summary = compute_ram_summary(master_total, clients)

	frappe.db.set_value(
		"Hbs Cloud IP Master",
		ip_name,
		{"used_ram": summary.used_gb, "pending_ram": summary.pending_gb},
		update_modified=False,
	)
	if clients:
		frappe.db.sql(
			"UPDATE `tabHbs Cloud IP` SET used_ram = %s, pending_ram = %s WHERE ip = %s",
			(summary.used_gb, summary.pending_gb, ip_name),
		)
	return summary.used_gb, summary.pending_gb


TRACKED_FIELDS = [
	("ip", "IP"),
	("vendor", "Vendor"),
	("server_name", "Server Name"),
	("port", "Port"),
	("company_name", "Party Name"),
	("no_of_users", "Users"),
	("extra_ram", "Extra RAM"),
	("status", "Status"),
	("remarks", "Remarks"),
	("acronis", "Acronis"),
	("contact_name", "Name"),
	("number", "Number"),
	("mail_id", "Mail ID"),
]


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


class HbsCloudIP(Document):
	def validate(self):
		if self.ip:
			master = frappe.db.get_value("Hbs Cloud IP Master", self.ip, ["vendor", "acronis"], as_dict=True)
			if master:
				self.vendor = master.vendor or ""
				self.acronis = master.acronis or ""

		if self.is_new():
			user = frappe.session.user if frappe.session else "Administrator"
			full_name = frappe.db.get_value("User", user, "full_name") or user
			if not self.change_logs:
				self.append("change_logs", {
					"changed_at": now_datetime(),
					"changed_by": f"{full_name} ({user})",
					"changes": f"Record created (IP: {self.ip or '-'}, Company: {self.company_name or '-'})",
				})
		else:
			before = self.get_doc_before_save()
			if before:
				diffs = compute_field_diffs(before.as_dict(), self.as_dict(), TRACKED_FIELDS)
				if diffs:
					user = frappe.session.user if frappe.session else "Administrator"
					full_name = frappe.db.get_value("User", user, "full_name") or user
					self.append("change_logs", {
						"changed_at": now_datetime(),
						"changed_by": f"{full_name} ({user})",
						"changes": " | ".join(diffs),
					})

	def on_update(self):
		before = self.get_doc_before_save()
		old_ip = before.ip if before else None
		if old_ip and old_ip != self.ip:
			recalculate_ip_master_ram(old_ip)
		if self.ip:
			recalculate_ip_master_ram(self.ip)

	def on_trash(self):
		if self.ip:
			recalculate_ip_master_ram(self.ip)

	def render_change_log_html(self):
		rows = list(reversed(self.get("change_logs") or []))
		if not rows:
			return '<div class="text-muted" style="padding:8px 0;">No changes logged yet.</div>'
		items = []
		for r in rows:
			dt_str = frappe.utils.format_datetime(r.changed_at, "dd-MM-yyyy hh:mm a") if r.changed_at else ""
			items.append(
				f"""
				<div style="border-left: 3px solid #3b82f6; background: #f8fafc; padding: 8px 12px; margin-bottom: 8px; border-radius: 0 6px 6px 0;">
					<div style="font-size: 11px; color: #64748b; margin-bottom: 3px;">
						<b>{escape_html(cstr(r.changed_by))}</b> &bull; {escape_html(dt_str)}
					</div>
					<div style="font-size: 12px; color: #0f172a; font-weight: 500;">{escape_html(cstr(r.changes))}</div>
				</div>
				"""
			)
		return "".join(items)


@frappe.whitelist()
def get_cloud_ip_change_log_html(name):
	doc = frappe.get_doc("Hbs Cloud IP", name)
	if not has_permission(doc, "read"):
		frappe.throw(_("Permission Denied"), frappe.PermissionError)
	return doc.render_change_log_html()


_read_excel_or_csv_rows = read_excel_or_csv_rows


@frappe.whitelist()
def import_cloud_ip_excel(file_url):
	"""Import/upsert Hbs Cloud IP rows from Excel/CSV, auto-creating missing IP Master records."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	headers, data_rows = read_excel_or_csv_rows(file_url)
	col_map = {h: idx for idx, h in enumerate(headers) if h}

	def get_val(row, *aliases):
		return extract_row_value(row, col_map, *aliases)

	if "IP" not in col_map:
		frappe.throw(_("Excel must contain an 'IP' column."))

	created = 0
	updated = 0
	skipped = 0

	for row in data_rows:
		if not any(row):
			continue
		ip_val = get_val(row, "IP")
		company_val = get_val(row, "COMPANY NAME", "COMPANY")
		if not ip_val or not company_val:
			skipped += 1
			continue

		vendor_val = get_val(row, "VENDOR")
		acronis_val = get_val(row, "ACRONIS")

		# Ensure IP exists in Hbs Cloud IP Master
		if not frappe.db.exists("Hbs Cloud IP Master", ip_val):
			m_doc = frappe.get_doc({
				"doctype": "Hbs Cloud IP Master",
				"ip": ip_val,
				"vendor": vendor_val,
				"acronis": acronis_val,
			})
			m_doc.insert(ignore_permissions=True)
		elif vendor_val or acronis_val:
			m_doc = frappe.get_doc("Hbs Cloud IP Master", ip_val)
			m_changed = False
			if vendor_val and not m_doc.vendor:
				m_doc.vendor = vendor_val
				m_changed = True
			if acronis_val and not m_doc.acronis:
				m_doc.acronis = acronis_val
				m_changed = True
			if m_changed:
				m_doc.save(ignore_permissions=True)

		existing_name = frappe.db.get_value(
			"Hbs Cloud IP",
			{"ip": ip_val, "company_name": company_val},
			"name",
		)

		raw_users = cstr(get_val(row, "NO OF USERS", "USERS") or "").strip()
		no_of_users_val = "Terminated" if raw_users.lower() == "terminated" else cstr(cint(raw_users or 0))
		payload = {
			"ip": ip_val,
			"server_name": get_val(row, "SERVER NAME", "SERVER"),
			"port": get_val(row, "PORT"),
			"company_name": company_val,
			"no_of_users": no_of_users_val,
			"extra_ram": get_val(row, "EXTRA RAM"),
			"status": get_val(row, "STATUS"),
			"remarks": get_val(row, "REMARKS", "REMARK"),
			"contact_name": get_val(row, "NAME", "CONTACT NAME"),
			"number": get_val(row, "NUMBER", "MOBILE", "PHONE"),
			"mail_id": get_val(row, "MAIL ID", "EMAIL", "EMAIL ID"),
		}

		if existing_name:
			doc = frappe.get_doc("Hbs Cloud IP", existing_name)
			for k, v in payload.items():
				if v not in ("", None) or k == "no_of_users":
					setattr(doc, k, v)
			doc.save(ignore_permissions=True)
			updated += 1
		else:
			doc = frappe.get_doc({"doctype": "Hbs Cloud IP", **payload})
			doc.insert(ignore_permissions=True)
			created += 1

	frappe.db.commit()
	return {
		"status": "success",
		"created": created,
		"updated": updated,
		"skipped": skipped,
		"message": _("Imported: {0} created, {1} updated, {2} skipped.").format(created, updated, skipped),
	}
