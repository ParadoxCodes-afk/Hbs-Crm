"""Excel/CSV importers and bulk data updaters for Hbs Tally Renewal."""

from collections import defaultdict
import datetime
import io
import re

import frappe
from frappe import _

from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.rules import (
	compute_renewal_transition,
	is_genuine_tally_serial,
)
from hbs_crm.hbs_crm.utils import is_owner_or_admin


def _read_uploaded_workbook_rows(file_url: str, lower_headers: bool = False) -> tuple[list[str], list]:
	"""Load an uploaded .xlsx or .xls file from Frappe File and return (headers, data_rows)."""
	if not file_url:
		frappe.throw(_("Excel file is required."))

	file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_name:
		frappe.throw(_("Uploaded file not found in system."))

	content = frappe.get_doc("File", file_name).get_content()
	if not content:
		frappe.throw(_("Uploaded file is empty or could not be read."))

	if isinstance(content, str):
		content = content.encode("utf-8")

	raw_headers: list[str] = []
	raw_data_rows: list = []

	if content.startswith(b"PK"):
		import openpyxl

		wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
		ws = wb.active
		raw_rows = list(ws.iter_rows(values_only=True))
		if raw_rows:
			raw_headers = [
				(str(c or "").strip().lower() if lower_headers else str(c or "").strip())
				for c in raw_rows[0]
			]
			raw_data_rows = raw_rows[1:]
	else:
		import xlrd

		wb = xlrd.open_workbook(file_contents=content)
		ws = wb.sheets()[0]
		raw_headers = [
			(str(ws.cell_value(0, c)).strip().lower() if lower_headers else str(ws.cell_value(0, c)).strip())
			for c in range(ws.ncols)
		]
		for r in range(1, ws.nrows):
			raw_data_rows.append([ws.cell_value(r, c) for c in range(ws.ncols)])

	return raw_headers, raw_data_rows


def _parse_excel_date(val, strip_comma_space: bool = False, extra_formats: tuple[str, ...] = ()):
	"""Parse Excel serial date, date/datetime object, or string into YYYY-MM-DD."""
	if not val:
		return None
	if isinstance(val, (datetime.date, datetime.datetime)):
		return val.strftime("%Y-%m-%d")
	if isinstance(val, (int, float)):
		try:
			return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(val))).strftime("%Y-%m-%d")
		except Exception:
			pass
	s = str(val).strip()
	if not s or s.lower() in ("none", "nan", "null", "-", "nat"):
		return None
	if strip_comma_space:
		if "," in s:
			s = s.split(",")[0].strip()
		elif " " in s:
			s = s.split(" ")[0].strip()
	formats = extra_formats or ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d-%b-%Y", "%d-%b-%y", "%d/%m/%y", "%d-%m-%y")
	for fmt in formats:
		try:
			return datetime.datetime.strptime(s, fmt).date().strftime("%Y-%m-%d")
		except ValueError:
			continue
	try:
		return str(frappe.utils.data.getdate(s))
	except Exception:
		return None


def import_past_remarks_from_file(file_url, overwrite=0):
	"""Upload and process past remarks Excel (.xlsx / .xls), grouping by serial number and updating records."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can import past remarks."), title=_("Permission Denied"))

	overwrite = frappe.utils.cint(overwrite) == 1
	headers, raw_data_rows = _read_uploaded_workbook_rows(file_url, lower_headers=True)

	rows = []
	for r in raw_data_rows:
		if not any(r):
			continue
		row_dict = {}
		for idx, h in enumerate(headers):
			val = r[idx] if idx < len(r) else ""
			if isinstance(val, (datetime.date, datetime.datetime)):
				val = val.strftime("%d-%b-%Y")
			row_dict[h] = str(val or "").strip()
		rows.append(row_dict)

	if not rows:
		return {"status": "error", "message": _("No data rows found in the uploaded Excel.")}

	sample = rows[0]
	serial_key = next((k for k in sample.keys() if "serial" in k), None)
	user_key = next((k for k in sample.keys() if "user" in k or "exec" in k), None)
	date_key = next((k for k in sample.keys() if "date" in k), None)
	time_key = next((k for k in sample.keys() if "time" in k), None)
	remark_key = next((k for k in sample.keys() if "remark" in k or "note" in k), None)

	if not serial_key or not remark_key:
		frappe.throw(_("Excel must contain at least 'Serial No' and 'Remarks' columns."))

	by_serial = defaultdict(list)
	for row in rows:
		s = row.get(serial_key, "").strip()
		if s.endswith(".0"):
			s = s[:-2]
		rem = row.get(remark_key, "").strip()
		if s and rem:
			by_serial[s].append({
				"user": row.get(user_key, "") if user_key else "",
				"date": row.get(date_key, "") if date_key else "",
				"time": row.get(time_key, "") if time_key else "",
				"remark": rem,
			})

	updated_count = 0
	skipped_count = 0
	not_found_count = 0

	for serial, entries in by_serial.items():
		doc_name = (
			frappe.db.get_value("Hbs Tally Renewal", {"tss_tally_serial": serial}, "name")
			or frappe.db.get_value("Hbs Tally Renewal", {"tally_serial": serial}, "name")
		)
		if not doc_name:
			not_found_count += 1
			continue

		existing = (frappe.db.get_value("Hbs Tally Renewal", doc_name, "old_remarks") or "").strip()
		if existing and not overwrite:
			skipped_count += 1
			continue

		lines = []
		for e in entries:
			prefix_parts = []
			if e["date"] or e["time"]:
				prefix_parts.append(f"{e['date']} {e['time']}".strip())
			if e["user"]:
				prefix_parts.append(e["user"])
			prefix = " | ".join(prefix_parts)
			lines.append(f"[{prefix}] {e['remark']}" if prefix else e["remark"])

		frappe.db.set_value("Hbs Tally Renewal", doc_name, "old_remarks", "\n".join(lines), update_modified=False)
		updated_count += 1

	frappe.db.commit()

	msg = _(
		"<b>Past Remarks Import Complete!</b><br><br>"
		"• <b>{0}</b> records updated with compiled remarks.<br>"
		"• <b>{1}</b> records skipped (already had remarks).<br>"
		"• <b>{2}</b> serial numbers not found in current database."
	).format(updated_count, skipped_count, not_found_count)

	return {
		"status": "success",
		"message": msg,
		"updated_count": updated_count,
		"skipped_count": skipped_count,
		"not_found_count": not_found_count,
	}


def import_renewals_from_excel(file_url):
	"""Custom fallback Excel importer for Hbs Tally Renewal records."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can import data."), title=_("Permission Denied"))

	raw_headers, raw_data_rows = _read_uploaded_workbook_rows(file_url, lower_headers=False)
	if not raw_headers or not raw_data_rows:
		return {"status": "error", "message": _("No data found in uploaded Excel.")}

	aliases_hooks = frappe.get_hooks("data_import_column_aliases") or {}
	aliases_dict = aliases_hooks.get("Hbs Tally Renewal", {})
	alias_map = {}
	if isinstance(aliases_dict, dict):
		for k, v in aliases_dict.items():
			fname = v[0] if isinstance(v, list) else v
			if fname:
				alias_map[str(k).strip().lower()] = fname

	meta = frappe.get_meta("Hbs Tally Renewal")
	field_types = {df.fieldname: df.fieldtype for df in meta.fields}

	field_map = {}
	for df in meta.fields:
		field_map[df.fieldname.lower()] = df.fieldname
		if df.label:
			field_map[df.label.strip().lower()] = df.fieldname

	for k, v in alias_map.items():
		field_map[k] = v

	field_map["id"] = "name"
	field_map["name"] = "name"
	field_map["serial no"] = "tally_serial"
	field_map["serial"] = "tally_serial"
	field_map["serial number"] = "tally_serial"
	field_map["product version"] = "tally_version"
	field_map["product ver"] = "tally_version"
	field_map["number version"] = "release"
	field_map["number ver"] = "release"

	col_to_field = {}
	for idx, h in enumerate(raw_headers):
		clean_h = str(h or "").strip().lower()
		if clean_h in field_map:
			col_to_field[idx] = field_map[clean_h]

	if not any(f in ("tally_serial", "tss_tally_serial", "name") for f in col_to_field.values()):
		frappe.throw(_("Excel must contain a 'Serial No' or 'ID' column to identify renewal records."))

	user_map = {
		"kps": "kps@hbsmail.in",
		"dev": "dev@hbsmail.in",
		"yogi": "yogi@hbsmail.in",
		"yogendra": "yogi@hbsmail.in",
		"admin": "Administrator",
		"administrator": "Administrator",
	}

	user_resolve_cache = {}

	def resolve_user(val):
		if not val:
			return None
		val_clean = str(val).strip()
		if val_clean in user_resolve_cache:
			return user_resolve_cache[val_clean]
		if frappe.db.exists("User", val_clean, cache=True):
			user_resolve_cache[val_clean] = val_clean
			return val_clean
		if val_clean.lower() in user_map:
			target = user_map[val_clean.lower()]
			if frappe.db.exists("User", target, cache=True):
				user_resolve_cache[val_clean] = target
				return target
		resolved = (
			frappe.db.get_value("User", {"username": val_clean.lower()})
			or frappe.db.get_value("User", {"username": val_clean})
			or frappe.db.get_value("User", {"first_name": val_clean})
			or frappe.db.get_value("User", {"full_name": val_clean})
		)
		res = resolved or val_clean
		user_resolve_cache[val_clean] = res
		return res

	total_rows = len(raw_data_rows)
	created_count = 0
	updated_count = 0
	failed_rows = []

	for row_idx, r in enumerate(raw_data_rows, start=2):
		if not any(r):
			continue

		if total_rows > 0 and (row_idx % max(1, total_rows // 25) == 0 or row_idx == total_rows + 1):
			pct = min(100.0, float(row_idx - 1) / total_rows * 100)
			frappe.publish_progress(
				pct,
				title=_("Importing Renewal Data"),
				description=_("Processed {0} of {1} rows... (Created: {2}, Updated: {3}, Skipped: {4})").format(
					row_idx - 1, total_rows, created_count, updated_count, len(failed_rows)
				),
			)

		row_data = {}
		for idx, val in enumerate(r):
			if idx not in col_to_field:
				continue
			fname = col_to_field[idx]
			if val is None or val == "":
				continue

			ftype = field_types.get(fname, "Data")
			if ftype in ("Date", "Datetime"):
				parsed_d = _parse_excel_date(val)
				if parsed_d:
					row_data[fname] = parsed_d
			elif ftype == "Link" and getattr(meta.get_field(fname), "options", None) == "User":
				row_data[fname] = resolve_user(val)
			elif ftype in ("Int", "Check"):
				try:
					row_data[fname] = frappe.utils.cint(float(str(val).strip()))
				except Exception:
					pass
			elif ftype in ("Float", "Currency"):
				try:
					row_data[fname] = frappe.utils.flt(str(val).strip())
				except Exception:
					pass
			else:
				s_val = str(val).strip()
				if s_val.endswith(".0") and (fname in ("tally_serial", "tss_tally_serial", "pincode", "cc_pincode", "portal_phone", "cc_phone", "cc_mobile", "portal_mobile") or fname.endswith("_serial")):
					s_val = s_val[:-2]
				row_data[fname] = s_val

		serial = row_data.get("tally_serial") or row_data.get("tss_tally_serial")
		doc_name = row_data.get("name")
		party = row_data.get("cc_acc_name") or row_data.get("portal_acc_name") or row_data.get("cc_contact") or ""

		if not serial and not doc_name:
			failed_rows.append({"row": row_idx, "serial": "-", "party": party or "-", "reason": _("Missing Serial Number or ID in row")})
			continue

		if serial:
			raw_serial = str(serial).strip()
			if not is_genuine_tally_serial(raw_serial):
				failed_rows.append({
					"row": row_idx,
					"serial": raw_serial,
					"party": party or "-",
					"reason": _("Invalid Tally Serial (Must be 9 digits starting with 7, digital root 9)"),
				})
				continue

		if not doc_name and serial:
			doc_name = (
				frappe.db.get_value("Hbs Tally Renewal", {"tally_serial": serial}, "name")
				or frappe.db.get_value("Hbs Tally Renewal", {"tss_tally_serial": serial}, "name")
			)

		try:
			if doc_name and frappe.db.exists("Hbs Tally Renewal", doc_name):
				doc = frappe.get_doc("Hbs Tally Renewal", doc_name)
				for k, v in row_data.items():
					if k != "name":
						doc.set(k, v)
				doc.flags.in_import = True
				doc.flags.ignore_permissions = True
				doc.save()
				updated_count += 1
			else:
				doc = frappe.new_doc("Hbs Tally Renewal")
				for k, v in row_data.items():
					if k != "name":
						doc.set(k, v)
				doc.flags.in_import = True
				doc.flags.ignore_permissions = True
				doc.insert()
				created_count += 1

			if (created_count + updated_count) % 50 == 0:
				frappe.db.commit()

		except Exception as e:
			err_msg = frappe.utils.strip_html(str(e)).strip()
			failed_rows.append({
				"row": row_idx,
				"serial": serial or doc_name or "-",
				"party": party or "-",
				"reason": err_msg or _("Database save error"),
			})

	frappe.publish_progress(100, title=_("Importing Renewal Data"), description=_("Import completed!"))
	frappe.db.commit()

	return {
		"status": "success",
		"created_count": created_count,
		"updated_count": updated_count,
		"skipped_count": len(failed_rows),
		"failed_rows": failed_rows,
	}


def update_secondary_data_from_excel(file_url):
	"""Update secondary data (License, TSS Expiry Date, Portal Partner Name, crm stage) for existing records."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can update data."), title=_("Permission Denied"))

	raw_headers, raw_data_rows = _read_uploaded_workbook_rows(file_url, lower_headers=False)
	if not raw_headers or not raw_data_rows:
		return {"status": "error", "message": _("No data found in uploaded Excel.")}

	def norm_header(h):
		return re.sub(r"[^a-z0-9]", "", str(h or "").lower())

	col_serial = col_license = col_expiry = col_partner = col_ref = col_stage = None
	for idx, h in enumerate(raw_headers):
		nh = norm_header(h)
		if nh in ("tsstallyserial", "tallyserial", "serialno", "serial", "serialnumber", "tssserial") and col_serial is None:
			col_serial = idx
		elif nh in ("license", "licensetype", "licence") and col_license is None:
			col_license = idx
		elif nh in ("tssexpirydate", "expirydate", "tssexpiry", "portalexpirydate", "accexpirydate") and col_expiry is None:
			col_expiry = idx
		elif nh in ("portalpartnername", "partnername", "portalpartner", "partner") and col_partner is None:
			col_partner = idx
		elif nh in ("referencestatus", "referencestate", "crmref", "refstatus", "reference", "ref") and col_ref is None:
			col_ref = idx
		elif nh in ("crmstage", "stage", "crm_stage") and col_stage is None:
			col_stage = idx

	if col_serial is None:
		frappe.throw(_("Excel must contain a 'TSS Tally Serial' column to identify renewal records."))

	existing_records = frappe.db.sql(
		"SELECT name, tally_serial, tss_tally_serial, cc_acc_name, portal_acc_name FROM `tabHbs Tally Renewal`",
		as_dict=True,
	)
	serial_map = {}
	for r in existing_records:
		if r.tally_serial:
			serial_map[str(r.tally_serial).strip()] = r
		if r.tss_tally_serial:
			serial_map[str(r.tss_tally_serial).strip()] = r
		if r.name:
			serial_map[str(r.name).strip()] = r

	def clean_license(val):
		if not val:
			return None
		s = str(val).strip()
		upper = s.upper()
		is_erp9 = "ERP9" in upper or "ERP 9" in upper or "ERP.9" in upper
		prefix = "TALLY.ERP9" if is_erp9 else "TALLY PRIME"
		for kw in ("AUDITOR", "GOLD", "SILVER"):
			if kw in upper:
				return f"{prefix} {kw}"
		for kw, target in (
			("SERVER", "TALLY PRIME SERVER"),
			("RENTAL", "RENTAL"),
			("NEW CASE", "NEW CASE"),
			("NEW", "NEW CASE"),
		):
			if kw in upper:
				return target
		return s

	def clean_ref_status(val):
		if not val:
			return None
		s = str(val).strip().upper()
		if "MOVE" in s or "OUT" in s:
			return "MOVED OUT"
		if "ACTIVE" in s:
			return "ACTIVE"
		if "COMP" in s:
			return "COMPETITION"
		return s

	total_rows = len(raw_data_rows)
	updated_count = 0
	failed_rows = []

	for row_idx, r in enumerate(raw_data_rows, start=2):
		if not any(r):
			continue

		if total_rows > 0 and (row_idx % max(1, total_rows // 20) == 0 or row_idx == total_rows + 1):
			pct = min(100.0, float(row_idx - 1) / total_rows * 100)
			frappe.publish_progress(
				pct,
				title=_("Updating Secondary Data"),
				description=_("Processed {0} of {1} rows... (Updated: {2}, Skipped: {3})").format(
					row_idx - 1, total_rows, updated_count, len(failed_rows)
				),
			)

		val_serial = r[col_serial] if col_serial < len(r) else None
		if val_serial is None or str(val_serial).strip() == "":
			failed_rows.append({"row": row_idx, "serial": "-", "party": "-", "reason": _("Missing TSS Tally Serial in row")})
			continue

		raw_serial = re.sub(r"\.0$", "", str(val_serial).strip())
		clean_serial = "".join(filter(str.isdigit, raw_serial))
		lookup_key = clean_serial if len(clean_serial) == 9 else raw_serial

		if not is_genuine_tally_serial(lookup_key):
			failed_rows.append({
				"row": row_idx,
				"serial": lookup_key,
				"party": "-",
				"reason": _("Invalid Tally Serial (Must be 9 digits starting with 7, digital root 9)"),
			})
			continue

		target_rec = serial_map.get(lookup_key) or serial_map.get(raw_serial)
		if not target_rec:
			partner_display = str(r[col_partner]).strip() if (col_partner is not None and col_partner < len(r) and r[col_partner]) else "-"
			failed_rows.append({"row": row_idx, "serial": lookup_key, "party": partner_display, "reason": _("Serial Number not found in Hbs Tally Renewal")})
			continue

		doc_name = target_rec.name
		party_display = target_rec.cc_acc_name or target_rec.portal_acc_name or "-"
		updates = {}

		if col_license is not None and col_license < len(r) and r[col_license]:
			lic = clean_license(r[col_license])
			if lic:
				updates["license"] = lic

		if col_expiry is not None and col_expiry < len(r) and r[col_expiry]:
			parsed_exp = _parse_excel_date(r[col_expiry])
			if parsed_exp:
				updates["acc_expiry_date"] = parsed_exp
				updates["portal_expiry_date"] = parsed_exp
			else:
				failed_rows.append({
					"row": row_idx,
					"serial": lookup_key,
					"party": party_display,
					"reason": _("Invalid TSS Expiry Date: {0}").format(r[col_expiry]),
				})
				continue

		if col_partner is not None and col_partner < len(r) and r[col_partner]:
			p_name = str(r[col_partner]).strip()
			if p_name:
				updates["portal_partner_name"] = p_name
				updates["partner_name"] = p_name

		if col_ref is not None and col_ref < len(r) and r[col_ref]:
			ref_val = clean_ref_status(r[col_ref])
			if ref_val:
				updates["crm_ref"] = ref_val

		if col_stage is not None and col_stage < len(r) and r[col_stage]:
			raw_stage = str(r[col_stage]).strip()
			if raw_stage:
				if col_ref is None and any(k in raw_stage.upper() for k in ("MOVE", "OUT", "ACTIVE", "COMPETITION")):
					ref_val = clean_ref_status(raw_stage)
					if ref_val:
						updates["crm_ref"] = ref_val
				else:
					c_stage = raw_stage
					c_upper = c_stage.upper()
					if "FOLLOW" in c_upper:
						c_stage = "IN FOLLOW-UP"
					elif "RESPOND" in c_upper:
						c_stage = "CUSTOMER NOT RESPONDING"
					elif "DEMO" in c_upper or "MEETING" in c_upper:
						c_stage = "DEMO/MEETING DONE"
					elif "LEAD" in c_upper:
						c_stage = "LEAD"
					elif "QUOTE" in c_upper or "QUOTATION" in c_upper:
						c_stage = "QUOTATION SENT"
					updates["crm_stage"] = c_stage

		if not updates:
			failed_rows.append({"row": row_idx, "serial": lookup_key, "party": party_display, "reason": _("No values found to update in this row")})
			continue

		try:
			frappe.db.set_value("Hbs Tally Renewal", doc_name, updates, update_modified=True)
			updated_count += 1
			if updated_count % 100 == 0:
				frappe.db.commit()
		except Exception as e:
			failed_rows.append({
				"row": row_idx,
				"serial": lookup_key,
				"party": party_display,
				"reason": frappe.utils.strip_html(str(e)).strip() or _("Database update error"),
			})

	frappe.publish_progress(100, title=_("Updating Secondary Data"), description=_("Update completed!"))
	frappe.db.commit()

	return {
		"status": "success",
		"report_title": _("📊 Secondary Data Update Report"),
		"created_count": 0,
		"updated_count": updated_count,
		"skipped_count": len(failed_rows),
		"failed_rows": failed_rows,
	}


def update_master_data_from_excel(file_url):
	"""Update Master Data (Portal tab & metrics) for Hbs Tally Renewal records from Customer Serials Report."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can update data."), title=_("Permission Denied"))

	raw_headers, raw_data_rows = _read_uploaded_workbook_rows(file_url, lower_headers=False)
	if not raw_headers or not raw_data_rows:
		return {"status": "error", "message": _("No data found in uploaded Excel.")}

	start_row_offset = 2
	if raw_data_rows:
		row2_str = " ".join([str(c or "").upper() for c in raw_data_rows[0]])
		if any(marker in row2_str for marker in ("NO USE", "NEW FIELD", "QUESTION MARK")):
			raw_data_rows = raw_data_rows[1:]
			start_row_offset = 3

	def norm(h):
		return re.sub(r"[^a-z0-9]", "", str(h or "").lower())

	cols: dict[str, int | None] = {
		k: None
		for k in (
			"serial", "serial_alt", "expiry", "flavor", "release", "account", "email", "admin_email",
			"address", "city", "pincode", "tss_priority", "mau", "prod_family", "rfm", "qau", "mca",
			"actvn", "last_ping", "gstin", "e_invoice", "avail_storage", "used_storage", "ira_quota", "tss_status",
		)
	}

	for idx, h in enumerate(raw_headers):
		n = norm(h)
		if n in ("customerserialcustomerserialname", "customerserialname", "tsstallyserial", "tallyserial", "serialno", "serialnumber") and cols["serial"] is None:
			cols["serial"] = idx
		elif n in ("tallyserialnumber", "customerserial") and cols["serial_alt"] is None:
			cols["serial_alt"] = idx
		elif n in ("tssrentalexpirydate", "tssexpirydate", "rentalexpirydate", "portalexpirydate") and cols["expiry"] is None:
			cols["expiry"] = idx
		elif n in ("flavor", "flavour", "tallyflavour") and cols["flavor"] is None:
			cols["flavor"] = idx
		elif (n in ("release", "version", "tallyrelease", "tallyversion", "releaseversion", "releaserversion", "tallyreleaseversion", "tallyreleaserversion", "productversion", "productver", "tallyprimerelease") or ("release" in n and "date" not in n) or ("version" in n and "turnover" not in n)) and cols["release"] is None:
			cols["release"] = idx
		elif n in ("account", "portalaccname", "accountname") and cols["account"] is None:
			cols["account"] = idx
		elif n in ("accountemailid", "accountemail", "portalemail") and cols["email"] is None:
			cols["email"] = idx
		elif n in ("customeraccountadminemailid", "customeraccountadminemail", "adminemailid", "adminid") and cols["admin_email"] is None:
			cols["admin_email"] = idx
		elif ("address" in n or n in ("customeraddress", "portaladdress")) and cols["address"] is None:
			cols["address"] = idx
		elif n in ("city", "customercity", "ledcity", "state", "customerstate", "portalstate") and cols["city"] is None:
			cols["city"] = idx
		elif n in ("pincode", "portalpincode", "pin") and cols["pincode"] is None:
			cols["pincode"] = idx
		elif n in ("tsspriority", "tssranking") and cols["tss_priority"] is None:
			cols["tss_priority"] = idx
		elif n in ("mau", "monthlyactiveusers") and cols["mau"] is None:
			cols["mau"] = idx
		elif n in ("productfamily",) and cols["prod_family"] is None:
			cols["prod_family"] = idx
		elif n in ("serialrfmsegmentation", "rfmsegmentation", "rfmsegment") and cols["rfm"] is None:
			cols["rfm"] = idx
		elif n in ("qau", "quarterlyactiveusers") and cols["qau"] is None:
			cols["qau"] = idx
		elif n in ("mcaflag",) and cols["mca"] is None:
			cols["mca"] = idx
		elif n in ("firstactvndatetime", "firstactivationdatetime", "firstactivationdate", "activationdate") and cols["actvn"] is None:
			cols["actvn"] = idx
		elif n in ("lastpingdate", "lastping") and cols["last_ping"] is None:
			cols["last_ping"] = idx
		elif n in ("primarygstinnumber", "primarygstin", "gstin", "gstinnumber") and cols["gstin"] is None:
			cols["gstin"] = idx
		elif n in ("gstineinvoiceenablementstatus", "gstineinvoicestatus", "einvoiceenablementstatus", "einvoicestatus") and cols["e_invoice"] is None:
			cols["e_invoice"] = idx
		elif n in ("availablestoragegb", "availablestorage") and cols["avail_storage"] is None:
			cols["avail_storage"] = idx
		elif n in ("usedstoragegb", "usedstorage") and cols["used_storage"] is None:
			cols["used_storage"] = idx
		elif n in ("docsbyiraquotaavailable", "docsbyiraquota") and cols["ira_quota"] is None:
			cols["ira_quota"] = idx
		elif n in ("tssstatus",) and cols["tss_status"] is None:
			cols["tss_status"] = idx

	if cols["serial"] is None:
		frappe.throw(_("Excel must contain a 'Customer Serial Name' or 'Tally Serial' column to identify renewal records."))

	existing_records = frappe.db.sql(
		"""
		SELECT `name`, `tally_serial`, `tss_tally_serial`, `cc_acc_name`, `portal_acc_name`, `acc_expiry_date`, `previous_tss_expiry_date`, `last_tss_renewal_date`, `crm_status`, `crm_ex_1`, `address`, `portal_address`, `release`, `tally_version`, `product_ver`, `state`
		FROM `tabHbs Tally Renewal`
		""",
		as_dict=True,
	)
	serial_map = {}
	for r in existing_records:
		if r.tally_serial:
			serial_map[str(r.tally_serial).strip()] = r
		if r.tss_tally_serial:
			serial_map[str(r.tss_tally_serial).strip()] = r

	master_date_fmts = ("%m/%d/%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%m-%d-%Y", "%d.%m.%Y", "%d-%b-%Y", "%d-%b-%y", "%d/%m/%y", "%d-%m-%y")

	def clean_flavour(val):
		if not val:
			return None, None
		s = str(val).strip()
		u = s.upper()
		is_erp9 = "ERP9" in u or "ERP 9" in u or "ERP.9" in u
		f_prefix = "Tally.ERP9" if is_erp9 else "Tally Prime"
		l_prefix = "TALLY.ERP9" if is_erp9 else "TALLY PRIME"
		for kw, title_kw in (("SILVER", "Silver"), ("GOLD", "Gold"), ("AUDITOR", "Auditor")):
			if kw in u:
				return f"{f_prefix} {title_kw}", f"{l_prefix} {kw}"
		for kw, f_label, l_label in (
			("SERVER", "Tally Prime Server", "TALLY PRIME SERVER"),
			("RENTAL", "Tally Prime Rental", "RENTAL"),
		):
			if kw in u:
				return f_label, l_label
		if s.lower().startswith("tally prime"):
			return s, s.upper()
		if s:
			return f"Tally Prime {s}", f"TALLY PRIME {u}"
		return s, s

	def cell(r, key):
		idx = cols[key]
		return r[idx] if (idx is not None and idx < len(r)) else None

	def valid_str(val):
		if val is None:
			return None
		s = str(val).strip()
		if not s or s.lower() in ("none", "nan", "null", "-"):
			return None
		return s

	total_rows = len(raw_data_rows)
	updated_count = 0
	created_count = 0
	failed_rows = []

	untagged_user = frappe.db.get_single_value("Hbs CRM Settings", "untagged_renewal_user") or "untagged@hbsmail.in"
	if not frappe.db.exists("User", untagged_user):
		u = frappe.new_doc("User")
		u.email = untagged_user
		u.first_name = "Untagged"
		u.send_welcome_email = 0
		u.insert(ignore_permissions=True)

	for r_offset, r in enumerate(raw_data_rows):
		row_idx = start_row_offset + r_offset
		if not any(r):
			continue

		if total_rows > 0 and (r_offset % max(1, total_rows // 20) == 0 or r_offset == total_rows - 1):
			pct = min(100.0, float(r_offset + 1) / total_rows * 100)
			frappe.publish_progress(
				pct,
				title=_("Updating Master Data"),
				description=_("Processed {0} of {1} rows... (Created: {2}, Updated: {3}, Skipped: {4})").format(
					r_offset + 1, total_rows, created_count, updated_count, len(failed_rows)
				),
			)

		val_serial = cell(r, "serial")
		if val_serial is None or str(val_serial).strip() == "":
			val_serial = cell(r, "serial_alt")
		if val_serial is None or str(val_serial).strip() == "":
			failed_rows.append({"row": row_idx, "serial": "-", "party": "-", "reason": _("Missing Tally Serial Number in row")})
			continue

		raw_serial = re.sub(r"\.0$", "", str(val_serial).strip())
		clean_serial = "".join(filter(str.isdigit, raw_serial))
		lookup_key = clean_serial if len(clean_serial) == 9 else raw_serial

		if not is_genuine_tally_serial(lookup_key):
			failed_rows.append({
				"row": row_idx,
				"serial": lookup_key,
				"party": "-",
				"reason": _("Invalid Tally Serial (Must be 9 digits starting with 7, digital root 9)"),
			})
			continue

		target_rec = serial_map.get(lookup_key) or serial_map.get(raw_serial)
		acc_display = valid_str(cell(r, "account")) or "-"
		doc_name = target_rec.name if target_rec else None
		party_display = (target_rec.cc_acc_name or target_rec.portal_acc_name or acc_display) if target_rec else acc_display

		updates = {}

		if cell(r, "flavor"):
			f_val, lic_val = clean_flavour(cell(r, "flavor"))
			if f_val:
				updates["flavour"] = f_val
			if lic_val:
				updates["license"] = lic_val

		if cell(r, "expiry"):
			p_exp = _parse_excel_date(cell(r, "expiry"), strip_comma_space=True, extra_formats=master_date_fmts)
			if p_exp:
				updates["portal_expiry_date"] = p_exp
				old_expiry = (target_rec.acc_expiry_date or target_rec.get("portal_expiry_date")) if target_rec else None
				if old_expiry:
					transition = compute_renewal_transition(
						old_exp=old_expiry,
						new_exp=p_exp,
						old_status=target_rec.get("crm_status"),
						new_status=target_rec.get("crm_status"),
						existing_last_renewal_date=target_rec.get("last_tss_renewal_date"),
						today=frappe.utils.today(),
					)
					if "previous_tss_expiry_date" in transition:
						updates.update(transition)
						updates["acc_expiry_date"] = p_exp
						if doc_name:
							try:
								from hbs_crm.hbs_crm.activity_logger import log_executive_activity

								activity_user = target_rec.get("crm_ex_1") or user
								log_msg = f"Auto-Renewed via Excel Update (Expiry extended from {old_expiry} to {p_exp})"
								log_executive_activity(
									reference_doctype="Hbs Tally Renewal",
									reference_name=doc_name,
									activity_type="Deal Won",
									details=log_msg,
									user=activity_user,
									party_name=party_display,
									status_before=target_rec.get("crm_status"),
									status_after="SOLD",
								)
								child_act = frappe.new_doc("Hbs Lead Activity")
								child_act.parent = doc_name
								child_act.parenttype = "Hbs Tally Renewal"
								child_act.parentfield = "custom_activities"
								child_act.user = activity_user
								child_act.date_time = frappe.utils.now_datetime()
								child_act.remark = log_msg
								child_act.insert(ignore_permissions=True)
							except Exception:
								pass
					elif not target_rec.acc_expiry_date:
						updates["acc_expiry_date"] = p_exp
				elif not target_rec or not target_rec.acc_expiry_date:
					updates["acc_expiry_date"] = p_exp

		if (rel := valid_str(cell(r, "release"))):
			updates["release"] = rel
			updates["tally_version"] = rel
			updates["product_ver"] = rel

		if (acc := valid_str(cell(r, "account"))):
			updates["portal_acc_name"] = acc

		if (em := valid_str(cell(r, "email"))):
			updates["account_id"] = em
			updates["portal_email"] = em

		if (adm := valid_str(cell(r, "admin_email"))):
			updates["admin_id"] = adm

		if cell(r, "address"):
			raw_addr = str(cell(r, "address")).strip()
			clean_addr = re.sub(r"^['\s,-]+|['\s,-]+$", "", raw_addr).strip()
			clean_addr = re.sub(r",\s*,+", ",", clean_addr).strip(" ,-")
			if clean_addr and clean_addr.lower() not in ("null", "none", "nan", "-"):
				updates["portal_address"] = clean_addr
				if not target_rec or not target_rec.address or str(target_rec.address).strip() in ("", "-", ", ,"):
					updates["address"] = clean_addr

		for col_key, fieldname in (
			("city", "state"),
			("prod_family", "product_family"),
			("rfm", "rfm_segment"),
			("last_ping", "last_ping_date"),
			("gstin", "gstin"),
			("e_invoice", "gstin_e_invoice_status"),
			("ira_quota", "docs_by_ira_quota"),
			("tss_status", "tss_status"),
		):
			if (val := valid_str(cell(r, col_key))):
				updates[fieldname] = val

		if cell(r, "pincode"):
			pin = re.sub(r"\.0$", "", str(cell(r, "pincode")).strip())
			if pin:
				updates["pincode"] = pin

		if (prio := valid_str(cell(r, "tss_priority"))):
			updates["tss_ranking"] = prio
			updates["crm_priority"] = prio

		for col_key, fieldname in (("mau", "mau"), ("qau", "qau"), ("mca", "mca_flag")):
			v = cell(r, col_key)
			if v is not None:
				updates[fieldname] = str(v).strip()

		if cell(r, "actvn"):
			act_d = _parse_excel_date(cell(r, "actvn"), strip_comma_space=True, extra_formats=master_date_fmts)
			if act_d:
				updates["acc_start_date"] = act_d

		for col_key, fieldname in (("avail_storage", "available_storage_gb"), ("used_storage", "used_storage_gb")):
			v = cell(r, col_key)
			if v is not None:
				s_val = str(v).strip()
				if s_val and s_val.lower() not in ("none", "nan", "null"):
					try:
						updates[fieldname] = float(s_val)
					except (ValueError, TypeError):
						pass

		if not updates:
			failed_rows.append({"row": row_idx, "serial": lookup_key, "party": party_display, "reason": _("No values found to update in this row")})
			continue

		updates["last_updated"] = frappe.utils.today()
		updates["crm_ref"] = "ACTIVE"

		try:
			if doc_name:
				frappe.db.set_value("Hbs Tally Renewal", doc_name, updates, update_modified=True)
				updated_count += 1
			else:
				new_doc = frappe.new_doc("Hbs Tally Renewal")
				new_doc.flags.in_import = True
				new_doc.tally_serial = lookup_key
				new_doc.tss_tally_serial = lookup_key
				new_doc.customer_serial = lookup_key
				new_doc.crm_ex_1 = untagged_user
				new_doc.owner = untagged_user
				for k, v in updates.items():
					setattr(new_doc, k, v)
				if updates.get("portal_acc_name"):
					new_doc.cc_acc_name = updates["portal_acc_name"]
				new_doc.insert(ignore_permissions=True)
				created_count += 1

				target_dict = frappe._dict({
					"name": new_doc.name,
					"tally_serial": lookup_key,
					"tss_tally_serial": lookup_key,
					"cc_acc_name": getattr(new_doc, "cc_acc_name", None),
					"portal_acc_name": getattr(new_doc, "portal_acc_name", None),
					"acc_expiry_date": getattr(new_doc, "acc_expiry_date", None),
					"address": getattr(new_doc, "address", None),
					"portal_address": getattr(new_doc, "portal_address", None),
					"release": getattr(new_doc, "release", None),
					"tally_version": getattr(new_doc, "tally_version", None),
					"product_ver": getattr(new_doc, "product_ver", None),
					"state": getattr(new_doc, "state", None),
				})
				serial_map[lookup_key] = target_dict
				if raw_serial:
					serial_map[raw_serial] = target_dict

			if (updated_count + created_count) % 100 == 0:
				frappe.db.commit()

		except Exception as e:
			failed_rows.append({
				"row": row_idx,
				"serial": lookup_key,
				"party": party_display,
				"reason": frappe.utils.strip_html(str(e)).strip() or _("Database save error"),
			})

	frappe.publish_progress(100, title=_("Updating Master Data"), description=_("Update completed!"))
	frappe.db.commit()

	return {
		"status": "success",
		"report_title": _("📊 Master Data (Portal) Update Report"),
		"created_count": created_count,
		"updated_count": updated_count,
		"skipped_count": len(failed_rows),
		"failed_rows": failed_rows,
	}


@frappe.whitelist()
def sync_customers_from_excel(file_url: str):
	"""Sync Hbs Tally Renewal.customer from an uploaded Excel (.xlsx/.xls) matched by Tally Serial."""
	if not is_owner_or_admin():
		frappe.throw(_("Only Owner or Admin can sync customers."), frappe.PermissionError)

	headers, rows = _read_uploaded_workbook_rows(file_url, lower_headers=True)
	if not headers:
		frappe.throw(_("Excel file has no header row."))

	serial_aliases = {"tss tally serial", "tally serial", "serial", "serial no", "serial number", "tss_tally_serial", "tally_serial"}
	cust_aliases = {"customer", "customer name", "ledger name", "ledger_name", "party name", "party_name", "account name"}
	master_aliases = {"master id", "master_id"}

	serial_idx = next((i for i, h in enumerate(headers) if h in serial_aliases), None)
	cust_idx = next((i for i, h in enumerate(headers) if h in cust_aliases), None)
	master_idx = next((i for i, h in enumerate(headers) if h in master_aliases), None)

	if serial_idx is None or (cust_idx is None and master_idx is None):
		frappe.throw(_("Excel must contain a Serial column (e.g. 'Tally Serial') and a Customer column (e.g. 'Customer' or 'Master ID')."))

	serial_to_renewal = {}
	for r in frappe.get_all("Hbs Tally Renewal", fields=["name", "tss_tally_serial", "tally_serial"]):
		for s in (r.tss_tally_serial, r.tally_serial):
			key = str(s or "").strip()
			if key and key not in serial_to_renewal:
				serial_to_renewal[key] = r.name

	cust_by_name, cust_by_label, cust_by_master = {}, {}, {}
	for c in frappe.get_all("Customer", fields=["name", "customer_name", "hbs_master_id"]):
		cust_by_name[c.name.strip().lower()] = c.name
		if c.customer_name:
			cust_by_label[c.customer_name.strip().lower()] = c.name
		if c.hbs_master_id:
			cust_by_master[str(c.hbs_master_id).strip()] = c.name

	def _clean_cell(val):
		if val is None:
			return ""
		if isinstance(val, float) and val.is_integer():
			return str(int(val))
		return str(val).strip()

	updated, renewal_not_found, customer_not_found, skipped = 0, 0, 0, 0
	rows_report = []
	for idx, row in enumerate(rows, start=2):
		serial = _clean_cell(row[serial_idx] if serial_idx < len(row) else "")
		cust_raw = _clean_cell(row[cust_idx] if cust_idx is not None and cust_idx < len(row) else "")
		master_raw = _clean_cell(row[master_idx] if master_idx is not None and master_idx < len(row) else "")
		input_cust = cust_raw or master_raw
		if not serial or not input_cust:
			skipped += 1
			rows_report.append({
				"row": idx,
				"serial": serial or "-",
				"renewal": "-",
				"customer": input_cust or "-",
				"status": "Skipped",
				"reason": "Missing Serial No or Customer/Master ID",
			})
			continue

		renewal_name = serial_to_renewal.get(serial)
		if not renewal_name:
			renewal_not_found += 1
			rows_report.append({
				"row": idx,
				"serial": serial,
				"renewal": "-",
				"customer": input_cust,
				"status": "Renewal Not Found",
				"reason": "No Hbs Tally Renewal matches this Serial No",
			})
			continue

		cust_name = (
			(cust_by_master.get(master_raw) if master_raw else None)
			or cust_by_name.get(cust_raw.lower())
			or cust_by_label.get(cust_raw.lower())
		)
		if not cust_name:
			customer_not_found += 1
			rows_report.append({
				"row": idx,
				"serial": serial,
				"renewal": renewal_name,
				"customer": input_cust,
				"status": "Customer Not Found",
				"reason": "No matching Customer found",
			})
			continue

		frappe.db.set_value("Hbs Tally Renewal", renewal_name, "customer", cust_name, update_modified=False)
		updated += 1
		rows_report.append({
			"row": idx,
			"serial": serial,
			"renewal": renewal_name,
			"customer": cust_name,
			"status": "Assigned",
			"reason": "Customer assigned successfully",
		})

	return {
		"updated": updated,
		"renewal_not_found": renewal_not_found,
		"customer_not_found": customer_not_found,
		"skipped": skipped,
		"rows_report": rows_report,
	}
