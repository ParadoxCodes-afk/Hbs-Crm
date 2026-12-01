"""Shared Excel (.xlsx) and CSV reader for HBS CRM importers."""

import csv
import io
import frappe
from frappe import _
from frappe.utils import cstr


def read_excel_or_csv_rows(file_url: str) -> tuple[list[str], list[tuple]]:
	"""Read an attached Frappe File (.xlsx or .csv) and return (upper_headers, data_rows)."""
	if not file_url:
		frappe.throw(_("Please upload an Excel or CSV file."))
	file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_name:
		frappe.throw(_("Uploaded file not found."))
	content = frappe.get_doc("File", file_name).get_content()
	if not content:
		frappe.throw(_("Uploaded file is empty."))

	raw_bytes = content.encode("utf-8") if isinstance(content, str) else content
	if raw_bytes.startswith(b"PK"):
		import openpyxl
		wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
		ws = wb.active
		all_rows = list(ws.iter_rows(values_only=True))
	else:
		text = raw_bytes.decode("utf-8-sig", errors="replace")
		all_rows = list(csv.reader(io.StringIO(text)))

	if not all_rows:
		frappe.throw(_("No rows found in uploaded file."))
	headers = [cstr(h or "").strip().upper() for h in all_rows[0]]
	return headers, all_rows[1:]


def extract_row_value(row: tuple | list, col_map: dict[str, int], *aliases: str) -> str:
	"""Return first non-empty cleaned string matching any column alias in col_map."""
	for alias in aliases:
		idx = col_map.get(alias)
		if idx is not None and idx < len(row) and row[idx] is not None:
			val = cstr(row[idx]).strip()
			if val and val.lower() not in ("none", "nan", "null"):
				return val
	return ""
