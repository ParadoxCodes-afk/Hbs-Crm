# Copyright (c) 2026, Hbs and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr, flt
from hbs_crm.hbs_crm.doctype.hbs_cloud_ip.hbs_cloud_ip import (
	has_cloud_ip_access,
	is_cloud_ip_admin,
	parse_ram_gb,
	recalculate_ip_master_ram,
	_read_excel_or_csv_rows,
)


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


class HbsCloudIPMaster(Document):
	def before_validate(self):
		if self.vendor:
			self.vendor = cstr(self.vendor).strip()
			if self.vendor and not frappe.db.exists("Hbs Cloud IP Vendor", self.vendor):
				frappe.get_doc({
					"doctype": "Hbs Cloud IP Vendor",
					"vendor_name": self.vendor,
				}).insert(ignore_permissions=True)

	def validate(self):
		self.pending_ram = round(flt(self.total_ram) - flt(self.used_ram), 2)

	def on_update(self):
		"""Auto-sync Vendor, Acronis, and RAM totals down to all linked Hbs Cloud IP client records."""
		before = self.get_doc_before_save()
		vendor_acronis_changed = (
			before
			and (cstr(before.vendor) != cstr(self.vendor) or cstr(before.acronis) != cstr(self.acronis))
		)
		if vendor_acronis_changed:
			linked_names = frappe.db.get_all("Hbs Cloud IP", filters={"ip": self.name}, pluck="name")
			for cname in linked_names:
				cdoc = frappe.get_doc("Hbs Cloud IP", cname)
				cdoc.vendor = self.vendor or ""
				cdoc.acronis = self.acronis or ""
				cdoc.save(ignore_permissions=True)

		recalculate_ip_master_ram(self.name)


@frappe.whitelist()
def backfill_all_ip_master_ram():
	"""Recalculate Used RAM & Pending RAM for all existing IP Master records."""
	for ip_name in frappe.db.get_all("Hbs Cloud IP Master", pluck="name"):
		recalculate_ip_master_ram(ip_name)
	frappe.db.commit()
	return {"status": "ok"}


@frappe.whitelist()
def import_cloud_ip_master_excel(file_url):
	"""Import/upsert Hbs Cloud IP Master rows (IP, Vendor, Acronis, Total RAM) from Excel/CSV."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	headers, data_rows = _read_excel_or_csv_rows(file_url)
	col_map = {h: idx for idx, h in enumerate(headers) if h}

	def get_val(row, *aliases):
		for a in aliases:
			idx = col_map.get(a)
			if idx is not None and idx < len(row) and row[idx] is not None:
				v = cstr(row[idx]).strip()
				if v and v.lower() not in ("none", "nan", "null"):
					return v
		return ""

	if "IP" not in col_map:
		frappe.throw(_("Excel must contain an 'IP' column."))

	created = 0
	updated = 0
	skipped = 0

	for row in data_rows:
		if not any(row):
			continue
		ip_val = get_val(row, "IP")
		if not ip_val:
			skipped += 1
			continue

		vendor_val = get_val(row, "VENDOR")
		acronis_val = get_val(row, "ACRONIS")
		total_ram_raw = get_val(row, "TOTAL RAM", "TOTAL RAM (GB)")
		total_ram_val = parse_ram_gb(total_ram_raw) if total_ram_raw else None

		if frappe.db.exists("Hbs Cloud IP Master", ip_val):
			doc = frappe.get_doc("Hbs Cloud IP Master", ip_val)
			if vendor_val:
				doc.vendor = vendor_val
			if acronis_val:
				doc.acronis = acronis_val
			if total_ram_val is not None:
				doc.total_ram = total_ram_val
			doc.save(ignore_permissions=True)
			updated += 1
		else:
			doc = frappe.get_doc({
				"doctype": "Hbs Cloud IP Master",
				"ip": ip_val,
				"vendor": vendor_val,
				"acronis": acronis_val,
				"total_ram": total_ram_val or 0,
			})
			doc.insert(ignore_permissions=True)
			created += 1

	frappe.db.commit()
	return {
		"status": "success",
		"created": created,
		"updated": updated,
		"skipped": skipped,
		"message": _("IP Master Imported: {0} created, {1} updated, {2} skipped.").format(created, updated, skipped),
	}
