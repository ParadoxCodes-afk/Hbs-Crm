import frappe
from frappe import _
from frappe.utils import cint, cstr
from hbs_crm.hbs_crm.domain.cloud_ip import (
	build_rdp_file_content,
	build_rdp_url,
	parse_numeric_users,
	validate_rdp_host,
	validate_rdp_port,
)
from hbs_crm.hbs_crm.doctype.hbs_cloud_ip.hbs_cloud_ip import has_cloud_ip_access, parse_ram_gb


EDITABLE_FIELDS = {
	"ip", "server_name", "port", "company_name", "no_of_users",
	"extra_ram", "status", "remarks", "contact_name", "number", "mail_id",
}


def _query_cloud_ip_rows(search=None, ip_filter=None, vendor_filter=None):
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
	return frappe.db.sql(
		f"""
		SELECT
			c.name, c.ip, c.vendor, c.server_name, c.port, c.company_name,
			c.no_of_users, c.extra_ram, c.status, c.remarks, c.acronis,
			COALESCE(m.total_ram, 0) AS server_ram,
			COALESCE(c.used_ram, 0) AS used_ram,
			COALESCE(c.pending_ram, 0) AS pending_ram,
			c.contact_name, c.number, c.mail_id, c.modified
		FROM `tabHbs Cloud IP` c
		LEFT JOIN `tabHbs Cloud IP Master` m ON m.name = c.ip
		WHERE {where_sql}
		ORDER BY c.ip ASC, c.company_name ASC
		""",
		tuple(params),
		as_dict=True,
	)


@frappe.whitelist()
def get_cloud_ip_sheet_data(search=None, ip_filter=None, vendor_filter=None):
	"""Return all Cloud IP rows, IP Master options, and summary totals for authorized users."""
	if not has_cloud_ip_access():
		frappe.throw(_("You are not authorized to view the Cloud IP Sheet."), frappe.PermissionError)
	rows = _query_cloud_ip_rows(search=search, ip_filter=ip_filter, vendor_filter=vendor_filter)

	masters = frappe.db.sql(
		"SELECT name, ip, vendor, acronis, COALESCE(total_ram, 0) AS total_ram FROM `tabHbs Cloud IP Master` ORDER BY ip ASC",
		as_dict=True,
	)
	vendors = sorted({m.vendor for m in masters if m.vendor})
	unique_ips = len({r.ip for r in rows if r.ip})
	active_rows = [
		r for r in rows
		if cstr(r.status or "").strip().lower() != "terminated"
	]
	total_users = int(sum(parse_numeric_users(r.no_of_users) for r in active_rows))
	total_ram_allocated = round(
		sum(parse_numeric_users(r.no_of_users) + parse_ram_gb(r.extra_ram) for r in active_rows),
		2,
	)

	for r in rows:
		r["rdp_url"] = _row_rdp_url(r)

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


def _coerce_field_value(fieldname, value):
	if fieldname == "no_of_users":
		raw_users = cstr(value or "").strip()
		return "Terminated" if raw_users.lower() == "terminated" else cstr(cint(raw_users or 0))
	return cstr(value or "").strip()


@frappe.whitelist()
def save_cloud_ip_cell(name, fieldname, value):
	"""Inline-update a single field on Hbs Cloud IP, triggering validation & change log."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)
	if fieldname not in EDITABLE_FIELDS:
		frappe.throw(_("Field {0} is not editable inline.").format(fieldname))

	doc = frappe.get_doc("Hbs Cloud IP", name)
	doc.check_permission("write")
	value = _coerce_field_value(fieldname, value)

	if cstr(getattr(doc, fieldname, "") or "") == value:
		return {"status": "unchanged", "vendor": doc.vendor, "acronis": doc.acronis}

	setattr(doc, fieldname, value)
	doc.save()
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


@frappe.whitelist(methods=["POST"])
def save_cloud_ip_batch(edits):
	"""Batch-save multiple inline cell edits grouped by document in a single round-trip."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	import json
	items = json.loads(edits) if isinstance(edits, str) else list(edits or [])
	if not items:
		return {"status": "unchanged", "updated_count": 0}

	by_doc = {}
	for item in items:
		name = cstr(item.get("name") or "").strip()
		fieldname = cstr(item.get("fieldname") or "").strip()
		if not name or fieldname not in EDITABLE_FIELDS:
			frappe.throw(_("Invalid field {0} in batch edit.").format(fieldname))
		by_doc.setdefault(name, {})[fieldname] = item.get("value")

	updated_names = []
	for name, changes in by_doc.items():
		doc = frappe.get_doc("Hbs Cloud IP", name)
		doc.check_permission("write")
		dirty = False
		for fieldname, raw_val in changes.items():
			val = _coerce_field_value(fieldname, raw_val)
			if cstr(getattr(doc, fieldname, "") or "") != val:
				setattr(doc, fieldname, val)
				dirty = True
		if dirty:
			doc.save()
			updated_names.append(doc.name)

	frappe.db.commit()
	return {"status": "updated", "updated_count": len(updated_names), "names": updated_names}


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
		"port": cstr(payload.get("port") or "").strip(),
		"company_name": company_val,
		"no_of_users": no_of_users_val,
		"extra_ram": cstr(payload.get("extra_ram") or "").strip(),
		"status": cstr(payload.get("status") or "").strip(),
		"remarks": cstr(payload.get("remarks") or "").strip(),
		"contact_name": cstr(payload.get("contact_name") or "").strip(),
		"number": cstr(payload.get("number") or "").strip(),
		"mail_id": cstr(payload.get("mail_id") or "").strip(),
	})
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	return {"status": "created", "name": doc.name}


def _is_terminated_row(row) -> bool:
	return (
		cstr(row.get("status") or "").strip().lower() == "terminated"
		or cstr(row.get("no_of_users") or "").strip().lower() == "terminated"
	)


def _row_rdp_url(row) -> str | None:
	if _is_terminated_row(row):
		return None
	try:
		return build_rdp_url(row.get("ip"), row.get("port"))
	except ValueError:
		return None


def _load_active_rdp_doc(name):
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)
	doc = frappe.get_doc("Hbs Cloud IP", name)
	doc.check_permission("read")
	if _is_terminated_row(doc):
		frappe.throw(_("Cannot launch Remote Desktop for a Terminated row."))
	try:
		host = validate_rdp_host(doc.ip)
		port = validate_rdp_port(doc.port)
	except ValueError as exc:
		frappe.throw(_(str(exc)))
	return doc, host, port


@frappe.whitelist(methods=["GET"])
def get_rdp_url(name):
	"""Return validated myrdp://HOST:PORT URI for an active Hbs Cloud IP row."""
	_, host, port = _load_active_rdp_doc(name)
	return build_rdp_url(host, port)


@frappe.whitelist(methods=["GET"])
def download_rdp_file(name):
	"""Download a .rdp connection file for an active Hbs Cloud IP row."""
	_, host, port = _load_active_rdp_doc(name)
	frappe.response["filename"] = f"{host}-{port}.rdp"
	frappe.response["filecontent"] = build_rdp_file_content(host, port)
	frappe.response["type"] = "download"


@frappe.whitelist(methods=["GET"])
def download_rdp_setup():
	"""Download a self-contained Windows .bat installer for the myrdp:// protocol (no Python/admin needed)."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	ps_lines = [
		"param([string]$Uri)",
		"if ($Uri -notmatch '^myrdp://([a-zA-Z0-9.-]{1,253}):(\\d{1,5})/?$') { exit 1 }",
		"$h = $Matches[1].ToLower(); $p = [int]$Matches[2]",
		"if ($p -lt 1 -or $p -gt 65535) { exit 1 }",
		"if ($h -match '^\\d+(\\.\\d+)*$') {",
		"  $ip = $null",
		"  if (-not [System.Net.IPAddress]::TryParse($h, [ref]$ip) -or $ip.AddressFamily -ne 'InterNetwork') { exit 1 }",
		"  $h = $ip.IPAddressToString",
		"} elseif ($h -notmatch '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$' -or $h -match '\\.\\d+$') {",
		"  exit 1",
		"}",
		'$f = Join-Path $env:TEMP ("hbs-rdp-" + [guid]::NewGuid().ToString("N") + ".rdp")',
		'@("full address:s:${h}:${p}", "prompt for credentials:i:1", "screen mode id:i:2") | Set-Content -Path $f -Encoding ASCII',
		'Start-Process mstsc.exe -ArgumentList "/edit", "`"$f`""',
	]
	import base64
	ps_b64 = base64.b64encode("\n".join(ps_lines).encode("utf-8")).decode("ascii")

	bat_lines = [
		"@echo off",
		"setlocal",
		'set "DIR=%LOCALAPPDATA%\\hbs-rdp"',
		'if not exist "%DIR%" mkdir "%DIR%"',
		f'powershell -NoProfile -Command "[IO.File]::WriteAllBytes(\'%DIR%\\rdp_launch.ps1\', [Convert]::FromBase64String(\'{ps_b64}\'))"',
		'reg add "HKCU\\Software\\Classes\\myrdp" /ve /d "URL:HBS RDP Protocol" /f >nul',
		'reg add "HKCU\\Software\\Classes\\myrdp" /v "URL Protocol" /d "" /f >nul',
		'reg add "HKCU\\Software\\Classes\\myrdp\\shell\\open\\command" /ve /d "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File \\"%DIR%\\rdp_launch.ps1\\" \\"%%1\\"" /f >nul',
		"echo.",
		"echo HBS RDP launcher installed successfully. You can close this window.",
		"pause",
	]
	frappe.response["filename"] = "hbs-rdp-setup.bat"
	frappe.response["filecontent"] = "\r\n".join(bat_lines) + "\r\n"
	frappe.response["type"] = "download"


@frappe.whitelist(methods=["GET"])
def export_cloud_ip_sheet(file_format="excel", search=None, ip_filter=None, vendor_filter=None):
	"""Export filtered Cloud IP Sheet rows as Excel (.xlsx) or CSV (.csv)."""
	if not has_cloud_ip_access():
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	rows = _query_cloud_ip_rows(search=search, ip_filter=ip_filter, vendor_filter=vendor_filter)
	table = [[
		"IP", "Vendor", "RAM", "Port", "Party Name", "Users",
		"Extra RAM", "Status", "Remarks", "Available RAM",
		"Acronis", "Name", "Number", "Mail ID",
	]]
	prev_ip = None
	for r in rows:
		is_first = r.ip != prev_ip
		if is_first:
			prev_ip = r.ip
		table.append([
			r.ip or "",
			r.vendor or "",
			r.server_ram if is_first else "",
			r.port or "",
			r.company_name or "",
			r.no_of_users if r.no_of_users is not None else "",
			r.extra_ram or "",
			r.status or "",
			r.remarks or "",
			r.pending_ram if is_first else "",
			r.acronis or "",
			r.contact_name or "",
			r.number or "",
			r.mail_id or "",
		])

	fmt = cstr(file_format or "excel").strip().lower()
	if fmt == "csv":
		import csv
		import io
		buf = io.StringIO()
		csv.writer(buf).writerows(table)
		frappe.response["filename"] = "cloud-ip-sheet.csv"
		frappe.response["filecontent"] = buf.getvalue()
		frappe.response["type"] = "download"
		return

	from frappe.utils.xlsxutils import make_xlsx
	xlsx_file = make_xlsx(table, "Cloud IP Sheet")
	frappe.response["filename"] = "cloud-ip-sheet.xlsx"
	frappe.response["filecontent"] = xlsx_file.getvalue()
	frappe.response["type"] = "binary"
