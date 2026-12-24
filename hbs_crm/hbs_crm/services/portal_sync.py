"""Tally Portal API synchronization service (HTTP session pooling + parallel batch sync)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import json
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import frappe
from frappe import _
from frappe.utils.password import get_decrypted_password
import requests
from requests.adapters import HTTPAdapter

from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.rules import compute_renewal_transition
from hbs_crm.hbs_crm.services.access_policy import is_owner_or_admin

# (portal_json_key, doc_fieldname, display_label, stringify)
PORTAL_FIELD_TABLE = (
	("edition", "edition", "Edition", False),
	("release", "release", "Release / Version", False),
	("release", "product_ver", "Product Version", False),
	("org_name", "portal_acc_name", "Portal Account Name", False),
	("contact_name", "portal_contact", "Portal Contact Person", False),
	("contact_email", "portal_email", "Portal Email", False),
	("contact_mobile", "portal_mobile", "Portal Mobile", False),
	("tss_priority", "ts9_priority", "TS9 Priority", False),
	("business_segment", "business_segment", "Business Segment", False),
	("account_id", "account_id", "Account ID", False),
	("account_admin_email_id", "admin_id", "Admin Email ID", False),
	("mau", "mau", "Monthly Active Users (MAU)", True),
	("qau", "qau", "Quarterly Active Users (QAU)", True),
	("rfm_segment", "rfm_segment", "RFM Segment", False),
)

VALID_BATCH_STATUSES = {"ACTIVE"}

_TRANSIENT_OR_AUTH_ERROR_TOKENS = (
	"invalid key",
	"invalid api",
	"api key",
	"apikey",
	"unauthorized",
	"forbidden",
	"rate",
	"limit",
	"too many",
	"timeout",
	"timed out",
	"try again",
	"busy",
	"unavailable",
	"maintenance",
	"internal error",
)


def is_confirmed_moved_out_response(raw_resp: dict | None) -> bool:
	"""Return True only when portal explicitly reports serial_status=0 / not tagged (not auth/rate-limit/transient)."""
	if not isinstance(raw_resp, dict):
		return False
	exp_det = raw_resp.get("expiry_details")
	if not isinstance(exp_det, dict):
		return False
	serial_data = exp_det.get("serial_data")
	if isinstance(serial_data, dict) and any(v not in (None, "", {}) for v in serial_data.values()):
		return False
	msg = str(
		(serial_data if isinstance(serial_data, str) else "")
		or exp_det.get("message")
		or raw_resp.get("message")
		or ""
	).strip().lower()
	if any(tok in msg for tok in _TRANSIENT_OR_AUTH_ERROR_TOKENS):
		return False
	if "not tagged" in msg:
		return True
	return exp_det.get("serial_status") == 0


def safe_parse_portal_date(val) -> datetime.date | None:
	"""Parse date from portal response supporting multiple date formats."""
	if not val:
		return None
	val_str = str(val).strip()
	for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y"):
		try:
			return datetime.datetime.strptime(val_str, fmt).date()
		except Exception:
			pass
	try:
		return frappe.utils.getdate(val_str)
	except Exception:
		return None


def build_tally_portal_url(base_url: str, apikey: str, serial: str) -> str:
	"""Build full Tally Portal API URL supporting base endpoint, placeholders, or full query URL."""
	if not base_url or not base_url.strip():
		raise ValueError("base_url is required.")

	base_url = base_url.strip()

	if "{serial}" in base_url or "{slnum}" in base_url or "{apikey}" in base_url:
		formatted = base_url.replace("{apikey}", apikey)
		return formatted.replace("{serial}", str(serial)).replace("{slnum}", str(serial))

	parsed = urlparse(base_url)
	if parsed.query:
		params = parse_qs(parsed.query)
		params["apikey"] = [apikey]
		params["slnum"] = [str(serial)]
		new_query = urlencode({k: v[0] for k, v in params.items()})
		return urlunparse(parsed._replace(query=new_query))

	clean_base = base_url.rstrip("?").rstrip("&")
	return f"{clean_base}?apikey={apikey}&slnum={serial}"


def _get_settings_password(fieldname: str) -> str:
	"""Decrypt a Password field of Hbs CRM Settings ("" if unset); a plain read only returns asterisks."""
	return (
		get_decrypted_password("Hbs CRM Settings", "Hbs CRM Settings", fieldname, raise_exception=False) or ""
	).strip()


def get_tally_portal_credentials() -> tuple[str, list[str]]:
	"""Retrieve and validate Tally Portal API credentials from Hbs CRM Settings."""
	base_url = (frappe.db.get_single_value("Hbs CRM Settings", "tally_portal_url") or "").strip()
	primary_key = _get_settings_password("tally_portal_apikey")
	secondary_key = _get_settings_password("tally_portal_apikey_secondary")

	if not base_url:
		frappe.throw(
			_("<b>Tally Portal API URL is missing!</b><br>Please configure <b>Tally Portal API URL</b> in <a href='/app/hbs-crm-settings' target='_blank'><b>Hbs CRM Settings</b></a> before syncing."),
			title=_("API Configuration Missing"),
		)

	if not primary_key:
		frappe.throw(
			_("<b>Primary API Key is missing!</b><br>Please configure <b>Primary API Key</b> in <a href='/app/hbs-crm-settings' target='_blank'><b>Hbs CRM Settings</b></a> before syncing."),
			title=_("API Configuration Missing"),
		)

	keys_to_try = [primary_key]
	if secondary_key and secondary_key != primary_key:
		keys_to_try.append(secondary_key)

	return base_url, keys_to_try


def fetch_portal_payload(
	session: requests.Session,
	base_url: str,
	keys_to_try: list[str],
	serial: str,
	timeout: int = 6,
) -> tuple[dict | None, dict | None, str]:
	"""Query Tally Portal API across configured keys without touching Frappe DB (thread-safe)."""
	res = None
	last_raw = None
	last_err = "Serial not mapped or inactive in portal"

	for apikey in keys_to_try:
		url = build_tally_portal_url(base_url, apikey, serial)
		try:
			r = session.get(url, timeout=timeout)
			resp = r.json() if r.status_code == 200 else None
		except Exception:
			resp = None

		if resp is not None:
			last_raw = resp

		if resp and isinstance(resp, dict):
			exp_det = resp.get("expiry_details")
			if isinstance(exp_det, dict):
				serial_data = exp_det.get("serial_data")
				has_data = isinstance(serial_data, dict) and any(
					v not in (None, "", {}) for v in serial_data.values()
				)
				if has_data:
					res = resp
					break
				api_msg = (serial_data if isinstance(serial_data, str) else None) or exp_det.get("message")
				if api_msg and str(api_msg).strip().upper() != "SUCCESS":
					last_err = str(api_msg).strip()
				else:
					last_err = "Serial not mapped or inactive in portal"
			elif isinstance(exp_det, str) and exp_det.strip():
				last_err = exp_det.strip()
			elif resp.get("message"):
				last_err = str(resp.get("message")).strip()

	if res is None and last_raw is None:
		last_err = "Portal API unreachable / timeout"

	return res, last_raw, last_err


def map_portal_payload_to_fields(res: dict, only_expiry: bool = False) -> tuple[dict, list[str], list[str]]:
	"""Pure mapping from Tally Portal response JSON to Hbs Tally Renewal field updates."""
	exp_det = res.get("expiry_details") if isinstance(res.get("expiry_details"), dict) else {}
	data = exp_det.get("serial_data", {}) if isinstance(exp_det.get("serial_data"), dict) else {}

	updates: dict = {}
	synced_fields: list[str] = []
	unsynced_fields: list[str] = []

	if not only_expiry:
		raw_flavour = data.get("flavour")
		if raw_flavour and str(raw_flavour).strip():
			val_f = str(raw_flavour).strip()
			if not val_f.lower().startswith("tally prime") and not val_f.lower().startswith("tally.prime"):
				updates["flavour"] = f"Tally Prime {val_f}"
			else:
				updates["flavour"] = val_f
			synced_fields.append("Tally Flavour")
		else:
			unsynced_fields.append("Tally Flavour")

		for json_key, fieldname, label, stringify in PORTAL_FIELD_TABLE:
			raw_val = data.get(json_key)
			has_val = (raw_val is not None) if stringify else bool(raw_val)
			if has_val:
				updates[fieldname] = str(raw_val) if stringify else raw_val
				synced_fields.append(label)
			else:
				unsynced_fields.append(label)

		act_str = data.get("activation_date")
		if act_str:
			parsed_act = safe_parse_portal_date(act_str)
			if parsed_act:
				updates["acc_start_date"] = parsed_act
				synced_fields.append("Activation Date")

	exp_str = data.get("expiry")
	if exp_str:
		parsed_date = safe_parse_portal_date(exp_str)
		if parsed_date:
			updates["portal_expiry_date"] = parsed_date
			if not only_expiry:
				updates["acc_expiry_date"] = parsed_date
			synced_fields.append("Portal Expiry Date")
		else:
			updates["portal_expiry_date"] = None
			unsynced_fields.append("Portal Expiry Date")
	else:
		updates["portal_expiry_date"] = None
		unsynced_fields.append("Portal Expiry Date")

	return updates, synced_fields, unsynced_fields


def check_portal_record(name: str, only_expiry: bool = False) -> dict:
	"""Sync a single Hbs Tally Renewal record with Tally Portal API."""
	only_expiry = bool(frappe.utils.cint(only_expiry) or str(only_expiry).strip().lower() == "true")

	doc = frappe.get_doc("Hbs Tally Renewal", name)
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user) and not frappe.has_permission(doc=doc, ptype="read", user=user):
		frappe.throw(_("You do not have permission to sync this renewal."), title=_("Permission Denied"))

	serial = str(doc.tally_serial or doc.tss_tally_serial or "").strip()
	if not serial:
		frappe.throw(_("Tally Serial Number is required."), title=_("Serial Number Missing"))

	base_url, keys_to_try = get_tally_portal_credentials()

	try:
		with requests.Session() as session:
			res, raw_resp, last_err = fetch_portal_payload(session, base_url, keys_to_try, serial)

		doc.response = json.dumps(res or raw_resp, indent=2)

		if res and isinstance(res, dict):
			updates, synced_fields, unsynced_fields = map_portal_payload_to_fields(res, only_expiry=only_expiry)
			for fieldname, value in updates.items():
				setattr(doc, fieldname, value)

			doc.status = "success"
			doc.error = None
			if not only_expiry:
				doc.crm_ref = "ACTIVE"
			if synced_fields:
				doc.last_updated_api = frappe.utils.nowdate()
			doc.flags.in_api_sync = True
			doc.save(ignore_permissions=True)
			frappe.db.commit()

			return {
				"status": "success",
				"message": _("Portal expiry synced successfully!") if only_expiry else _("Portal details fetched successfully!"),
				"synced_count": len(synced_fields),
				"unsynced_count": len(unsynced_fields),
				"synced_fields": synced_fields,
				"unsynced_fields": unsynced_fields,
				"portal_expiry_date": str(doc.portal_expiry_date or ""),
			}

		confirmed_moved_out = is_confirmed_moved_out_response(raw_resp)
		if confirmed_moved_out:
			doc.portal_expiry_date = None
			if not only_expiry:
				doc.crm_ref = "MOVED OUT"
				doc.status = "error"
				doc.error = str(last_err)
			doc.flags.in_api_sync = True
			doc.save(ignore_permissions=True)
			frappe.db.commit()
			return {"status": "error", "message": last_err, "clear_portal_expiry": True}

		if not only_expiry:
			doc.status = "error"
			doc.error = str(last_err)
			doc.flags.in_api_sync = True
			doc.save(ignore_permissions=True)
			frappe.db.commit()
		return {"status": "error", "message": last_err}
	except Exception as e:
		if not only_expiry:
			doc.status = "error"
			doc.error = str(e)
			doc.flags.in_api_sync = True
			doc.save(ignore_permissions=True)
			frappe.db.commit()
		frappe.throw(str(e))


def sync_portal_batch_records(names) -> dict:
	"""Sync a batch of Hbs Tally Renewal records in parallel using pooled HTTP + batch DB writes."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can sync Tally Portal API."), title=_("Permission Denied"))

	if isinstance(names, str):
		try:
			names = json.loads(names)
		except Exception:
			names = [names]
	if not isinstance(names, (list, tuple)):
		names = [names]

	if not names:
		return {
			"status": "success",
			"success_count": 0,
			"failed_count": 0,
			"total_fields_updated": 0,
			"results": [],
		}

	rows_list = frappe.get_all(
		"Hbs Tally Renewal",
		filters={"name": ["in", list(names)]},
		fields=[
			"name", "cc_acc_name", "portal_acc_name", "tally_serial", "crm_ref",
			"crm_status", "acc_expiry_date", "previous_tss_expiry_date", "last_tss_renewal_date",
		],
	)
	rows_by_name = {str(r["name"]): r for r in rows_list}

	pre_results: dict[str, dict] = {}
	eligible: list[tuple[str, str, str]] = []

	for raw_name in names:
		key = str(raw_name)
		row = rows_by_name.get(key)
		if not row:
			pre_results[key] = {
				"name": raw_name,
				"company_name": "-",
				"serial": "-",
				"status": "failed",
				"message": "Record not found",
			}
			continue

		name = row["name"]
		company = (row.get("cc_acc_name") or row.get("portal_acc_name") or str(name)).strip()
		serial = str(row.get("tally_serial") or "").strip()
		if not serial:
			pre_results[key] = {
				"name": name,
				"company_name": company,
				"serial": "-",
				"status": "failed",
				"message": "Missing Tally Serial Number",
			}
			continue

		if (row.get("crm_ref") or "").strip().upper() not in VALID_BATCH_STATUSES:
			pre_results[key] = {
				"name": name,
				"company_name": company,
				"serial": serial,
				"status": "skipped",
				"message": f"Skipped: Reference status ({row.get('crm_ref') or 'Blank'}) is not Active",
			}
			continue

		eligible.append((name, company, serial))

	fetched: dict[str, tuple[dict | None, dict | None, str]] = {}
	if eligible:
		base_url, keys_to_try = get_tally_portal_credentials()
		with requests.Session() as session:
			adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
			session.mount("https://", adapter)
			session.mount("http://", adapter)
			with ThreadPoolExecutor(max_workers=min(5, len(eligible))) as pool:
				future_map = {
					pool.submit(fetch_portal_payload, session, base_url, keys_to_try, serial): name
					for name, _, serial in eligible
				}
				for future in as_completed(future_map):
					rec_name = future_map[future]
					try:
						fetched[rec_name] = future.result()
					except Exception as exc:
						fetched[rec_name] = (None, None, str(exc))

	today = frappe.utils.nowdate()
	eligible_map = {name: (company, serial) for name, company, serial in eligible}

	results = []
	success = 0
	failed = 0
	total_fields_updated = 0
	dirty = False

	for raw_name in names:
		key = str(raw_name)
		if key in pre_results:
			failed += 1
			results.append(pre_results[key])
			continue

		row = rows_by_name[key]
		name = row["name"]
		company, serial = eligible_map[name]
		res, raw_resp, last_err = fetched.get(name, (None, None, "Portal sync returned no data"))
		if res and isinstance(res, dict):
			updates, synced_fields, _ = map_portal_payload_to_fields(res, only_expiry=False)
			db_updates = {
				**updates,
				"response": json.dumps(res or raw_resp, indent=2),
				"status": "success",
				"error": None,
				"crm_ref": "ACTIVE",
			}
			old_exp = row.get("acc_expiry_date")
			new_exp = updates.get("acc_expiry_date")
			if old_exp and new_exp:
				transition = compute_renewal_transition(
					old_exp=old_exp,
					new_exp=new_exp,
					old_status=row.get("crm_status"),
					new_status=row.get("crm_status"),
					existing_last_renewal_date=row.get("last_tss_renewal_date"),
					today=today,
				)
				if "previous_tss_expiry_date" in transition:
					db_updates.update(transition)
			if synced_fields:
				db_updates["last_updated_api"] = today
			frappe.db.set_value("Hbs Tally Renewal", name, db_updates, update_modified=True)
			dirty = True
			success += 1
			synced_count = len(synced_fields)
			total_fields_updated += synced_count
			results.append({
				"name": name,
				"company_name": company,
				"serial": serial,
				"status": "success",
				"fields_updated": synced_count,
				"message": f"Synced ({synced_count} fields updated)",
			})
		else:
			err_msg = last_err or "Portal sync returned no data"
			err_updates = {
				"response": json.dumps(raw_resp, indent=2) if raw_resp is not None else None,
				"status": "error",
				"error": str(err_msg),
			}
			if is_confirmed_moved_out_response(raw_resp):
				err_updates["crm_ref"] = "MOVED OUT"
				err_updates["portal_expiry_date"] = None
			frappe.db.set_value("Hbs Tally Renewal", name, err_updates, update_modified=True)
			dirty = True
			failed += 1
			results.append({
				"name": name,
				"company_name": company,
				"serial": serial,
				"status": "failed",
				"message": err_msg,
			})

	if dirty:
		frappe.db.commit()

	return {
		"status": "success",
		"success_count": success,
		"failed_count": failed,
		"total_fields_updated": total_fields_updated,
		"results": results,
	}


def _get_priority_window(today_date=None):
	"""Return (1st day of current month - 2, last day of current month + 2)."""
	from frappe.utils import add_months, get_first_day, get_last_day, getdate, nowdate

	ref = getdate(today_date or nowdate())
	return get_first_day(add_months(ref, -2)), get_last_day(add_months(ref, 2))


def _get_auto_sync_candidates(priority: bool, window_start, window_end) -> list[str]:
	"""Return ACTIVE Hbs Tally Renewal names for 9 AM priority window or 9 PM remaining batch."""
	date_cond = (
		"acc_expiry_date BETWEEN %s AND %s"
		if priority
		else "(acc_expiry_date IS NULL OR acc_expiry_date < %s OR acc_expiry_date > %s)"
	)
	rows = frappe.db.sql(
		f"""
		SELECT name
		FROM `tabHbs Tally Renewal`
		WHERE COALESCE(TRIM(tally_serial), '') != ''
		  AND UPPER(TRIM(COALESCE(crm_ref, ''))) = 'ACTIVE'
		  AND {date_cond}
		ORDER BY acc_expiry_date ASC, name ASC
		""",
		(window_start, window_end),
	)
	return [r[0] for r in rows]


def _execute_auto_portal_sync(run_type: str, priority: bool, chunk_size: int = 100):
	"""Run scheduled Tally Portal sync in chunks and record an Hbs Portal Sync Log."""
	from frappe.utils import cint, now_datetime

	window_start, window_end = _get_priority_window()
	if not cint(frappe.db.get_single_value("Hbs CRM Settings", "enable_tally_auto_sync")):
		log = frappe.get_doc({
			"doctype": "Hbs Portal Sync Log",
			"run_type": run_type,
			"status": "Skipped",
			"started_at": now_datetime(),
			"completed_at": now_datetime(),
			"window_start": window_start,
			"window_end": window_end,
			"summary_log": "Skipped: 'Enable Daily Auto Sync for Renewals' is disabled in Hbs CRM Settings.",
		})
		log.insert(ignore_permissions=True)
		frappe.db.commit()
		return log.name

	log = frappe.get_doc({
		"doctype": "Hbs Portal Sync Log",
		"run_type": run_type,
		"status": "Running",
		"started_at": now_datetime(),
		"window_start": window_start,
		"window_end": window_end,
	})
	log.insert(ignore_permissions=True)
	frappe.db.commit()

	total = 0
	success = 0
	failed = 0
	fields_updated = 0
	detail_lines: list[str] = []

	try:
		get_tally_portal_credentials()
		candidates = _get_auto_sync_candidates(priority, window_start, window_end)
		total = len(candidates)

		for idx in range(0, total, chunk_size):
			chunk = candidates[idx : idx + chunk_size]
			res = sync_portal_batch_records(chunk)
			success += res.get("success_count", 0)
			failed += res.get("failed_count", 0)
			fields_updated += res.get("total_fields_updated", 0)
			for item in res.get("results") or []:
				serial = item.get("serial") or item.get("name")
				company = item.get("company_name") or "-"
				if item.get("status") == "success":
					detail_lines.append(f"[OK] {serial} ({item.get('name')}) - {company} | {item.get('fields_updated', 0)} field(s) updated")
				else:
					detail_lines.append(f"[FAIL] {serial} ({item.get('name')}) - {company} | {item.get('message')}")

		details_block = ("\n" + "\n".join(detail_lines)) if detail_lines else ""
		if total == 0:
			final_status = "Completed"
			summary = "No eligible ACTIVE records found for this window."
		elif failed == 0:
			final_status = "Completed"
			summary = f"Synced {success}/{total} records ({fields_updated} fields updated)." + details_block
		elif success > 0:
			final_status = "Partial"
			summary = f"Synced {success}/{total} records, {failed} failed ({fields_updated} fields updated)." + details_block
		else:
			final_status = "Failed"
			summary = f"All {failed}/{total} records failed." + details_block

		frappe.db.set_value(
			"Hbs Portal Sync Log",
			log.name,
			{
				"status": final_status,
				"completed_at": now_datetime(),
				"total_candidates": total,
				"success_count": success,
				"failed_count": failed,
				"fields_updated": fields_updated,
				"summary_log": summary,
			},
		)
		frappe.db.commit()
		return log.name
	except Exception as exc:
		frappe.log_error(frappe.get_traceback(), f"Auto Portal Sync Failed ({run_type})")
		frappe.db.set_value(
			"Hbs Portal Sync Log",
			log.name,
			{
				"status": "Failed",
				"completed_at": now_datetime(),
				"total_candidates": total,
				"success_count": success,
				"failed_count": failed,
				"fields_updated": fields_updated,
				"summary_log": f"Aborted with error: {exc}\n" + "\n".join(detail_lines),
			},
		)
		frappe.db.commit()
		return log.name


def run_auto_portal_sync_priority():
	"""9:00 AM cron: sync ACTIVE renewals expiring within [month-2 .. month+2]."""
	frappe.enqueue(
		"hbs_crm.hbs_crm.services.portal_sync._execute_auto_portal_sync",
		queue="long",
		timeout=3600,
		run_type="9 AM Priority",
		priority=True,
	)


def run_auto_portal_sync_remaining():
	"""9:00 PM cron: sync remaining ACTIVE renewals outside the 9 AM window."""
	frappe.enqueue(
		"hbs_crm.hbs_crm.services.portal_sync._execute_auto_portal_sync",
		queue="long",
		timeout=3600,
		run_type="9 PM Remaining",
		priority=False,
	)
