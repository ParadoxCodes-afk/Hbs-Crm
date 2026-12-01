"""Pure Python domain rules for Hbs Tally Renewal (zero Frappe imports)."""

import datetime
import re


SOLD_STATUSES = frozenset({"sold", "won", "renewed", "closed - won"})


def _to_date(val) -> datetime.date | None:
	if not val:
		return None
	if isinstance(val, datetime.datetime):
		return val.date()
	if isinstance(val, datetime.date):
		return val
	try:
		return datetime.date.fromisoformat(str(val).strip()[:10])
	except Exception:
		return None


def compute_renewal_transition(
	old_exp,
	new_exp,
	old_status: str | None,
	new_status: str | None,
	existing_last_renewal_date,
	today,
	last_renewal_manually_changed: bool = False,
) -> dict:
	"""Compute previous_tss_expiry_date, crm_status, and last_tss_renewal_date on expiry/status change."""
	updates = {}
	old_d = _to_date(old_exp)
	new_d = _to_date(new_exp)
	today_d = _to_date(today) or datetime.date.today()
	last_ren_d = _to_date(existing_last_renewal_date)

	old_st_norm = (old_status or "").strip().lower()
	new_st_norm = (new_status or "").strip().lower()
	is_expiry_jump = bool(old_d and new_d and (new_d - old_d).days > 90)

	if is_expiry_jump:
		updates["previous_tss_expiry_date"] = old_d.isoformat()
		updates["crm_status"] = "SOLD"
		if not last_renewal_manually_changed:
			within_30_days = bool(
				old_st_norm in SOLD_STATUSES
				and last_ren_d
				and 0 <= (today_d - last_ren_d).days <= 30
			)
			if not within_30_days:
				updates["last_tss_renewal_date"] = today_d.isoformat()
	elif new_st_norm in SOLD_STATUSES:
		status_changed = old_st_norm != new_st_norm
		if not last_renewal_manually_changed and (not last_ren_d or status_changed):
			updates["last_tss_renewal_date"] = today_d.isoformat()

	return updates


def format_tally_version(ver) -> str:
	"""Format version string so numeric/raw releases (e.g., '7.1') become 'Tally Prime 7.1'."""
	if not ver:
		return ""
	ver_str = str(ver).strip()
	if not ver_str:
		return ""
	if ver_str.lower().startswith("tally"):
		return ver_str
	if ver_str.lower().startswith("prime"):
		return f"Tally {ver_str}"
	return f"Tally Prime {ver_str}"


def is_genuine_tally_serial(serial) -> bool:
	"""Validate that a serial conforms to genuine Tally serial rules:
	1. Exactly 9 numeric digits
	2. Starts with '7'
	3. Digital root sum equals 9
	"""
	if not serial:
		return False
	raw_serial = str(serial).strip()
	if raw_serial.endswith(".0"):
		raw_serial = raw_serial[:-2].strip()
	digits = "".join(filter(str.isdigit, raw_serial))
	if len(digits) != 9 or len(raw_serial) != 9 or not raw_serial.isdigit():
		return False
	if not digits.startswith("7"):
		return False
	sum_digits = sum(int(d) for d in digits)
	while sum_digits >= 10:
		sum_digits = sum(int(d) for d in str(sum_digits))
	return sum_digits == 9


def extract_renewal_pi_and_prefix(val):
	"""Extract prefix, serial number, and optional suffix from strings like 'HBS/PI/91957' or '91957'."""
	if not val:
		return "HBS/PI", 0, None
	val_str = str(val).strip()
	m = re.match(r"^(.*?/)?(\d+)(/.*)?$", val_str)
	if m:
		prefix = (m.group(1) or "HBS/PI/").rstrip("/")
		number = int(m.group(2))
		suffix = (m.group(3) or "").lstrip("/") or None
		return prefix, number, suffix
	digits = re.findall(r"\d+", val_str)
	if digits:
		return "HBS/PI", int(digits[0]), None
	return "HBS/PI", 0, None
