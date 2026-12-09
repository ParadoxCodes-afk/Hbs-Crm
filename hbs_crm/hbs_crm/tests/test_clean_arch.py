"""Pure Python unit tests for domain/cloud_ip and services/portal_sync (no Frappe DB required)."""

import datetime
import unittest

from hbs_crm.hbs_crm.domain.cloud_ip import (
	RamSummary,
	build_rdp_file_content,
	build_rdp_url,
	compute_field_diffs,
	compute_ram_summary,
	parse_ram_gb,
	parse_rdp_url,
	validate_rdp_host,
	validate_rdp_port,
)
from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.rules import (
	compute_renewal_transition,
	extract_renewal_pi_and_prefix,
	format_tally_version,
	is_genuine_tally_serial,
)
from hbs_crm.hbs_crm.services.portal_sync import (
	build_tally_portal_url,
	fetch_portal_payload,
	is_confirmed_moved_out_response,
	map_portal_payload_to_fields,
	safe_parse_portal_date,
)


class _FakeResponse:
	def __init__(self, status_code: int, payload: dict | None):
		self.status_code = status_code
		self._payload = payload

	def json(self):
		return self._payload


class _FakeSession:
	def __init__(self, responses_by_key: dict[str, _FakeResponse]):
		self.responses_by_key = responses_by_key
		self.calls: list[str] = []

	def get(self, url: str, timeout: int = 6):
		self.calls.append(url)
		for key, resp in self.responses_by_key.items():
			if key in url:
				return resp
		return _FakeResponse(404, None)


class TestCloudIpDomain(unittest.TestCase):
	def test_parse_ram_gb_handles_units_and_blanks(self):
		self.assertEqual(parse_ram_gb("16 GB"), 16.0)
		self.assertEqual(parse_ram_gb("32.5gb"), 32.5)
		self.assertEqual(parse_ram_gb(64), 64.0)
		self.assertEqual(parse_ram_gb(""), 0.0)
		self.assertEqual(parse_ram_gb(None), 0.0)
		self.assertEqual(parse_ram_gb("invalid"), 0.0)

	def test_compute_ram_summary(self):
		summary = compute_ram_summary(
			"20 GB",
			[
				{"no_of_users": 3, "extra_ram": 0, "status": ""},
				{"no_of_users": 3, "extra_ram": "0", "status": "Trial"},
				{"no_of_users": 3, "extra_ram": None, "status": "Dedicated server"},
				{"no_of_users": "Terminated", "extra_ram": 0, "status": ""},
				{"no_of_users": "User 2", "extra_ram": 0, "status": ""},
				{"no_of_users": 5, "extra_ram": 2, "status": "Terminated"},
			],
		)
		self.assertEqual(summary, RamSummary(master_total_gb=20.0, used_gb=9.0, pending_gb=11.0))

	def test_compute_field_diffs(self):
		old = {"ip": "1.1.1.1", "client_ram": "16 GB", "users": 5}
		new = {"ip": "1.1.1.1", "client_ram": "32 GB", "users": 10}
		diffs = compute_field_diffs(old, new, [("ip", "IP"), ("client_ram", "Client RAM"), ("users", "Users")])
		self.assertEqual(diffs, ["Client RAM: 16 GB → 32 GB", "Users: 5 → 10"])


class TestPortalSyncPure(unittest.TestCase):
	def test_build_tally_portal_url_modes(self):
		self.assertEqual(
			build_tally_portal_url("https://api.example.com/expiry", "k1", "123456789"),
			"https://api.example.com/expiry?apikey=k1&slnum=123456789",
		)
		self.assertEqual(
			build_tally_portal_url("https://api.example.com/{apikey}/{serial}", "k2", "999"),
			"https://api.example.com/k2/999",
		)

	def test_safe_parse_portal_date(self):
		self.assertEqual(safe_parse_portal_date("15-08-2026"), datetime.date(2026, 8, 15))
		self.assertEqual(safe_parse_portal_date("2026-08-15"), datetime.date(2026, 8, 15))
		self.assertIsNone(safe_parse_portal_date(""))

	def test_map_portal_payload_to_fields_full_and_only_expiry(self):
		payload = {
			"expiry_details": {
				"serial_status": 1,
				"serial_data": {
					"flavour": "Gold",
					"edition": "Multi User",
					"release": "5.0",
					"org_name": "Acme Ltd",
					"mau": 0,
					"expiry": "31-12-2026",
				},
			}
		}
		updates, synced, unsynced = map_portal_payload_to_fields(payload, only_expiry=False)
		self.assertEqual(updates["flavour"], "Tally Prime Gold")
		self.assertEqual(updates["release"], "5.0")
		self.assertEqual(updates["product_ver"], "5.0")
		self.assertEqual(updates["mau"], "0")
		self.assertEqual(updates["portal_expiry_date"], datetime.date(2026, 12, 31))
		self.assertEqual(updates["acc_expiry_date"], datetime.date(2026, 12, 31))
		self.assertIn("Tally Flavour", synced)
		self.assertIn("Portal Expiry Date", synced)
		self.assertIn("Portal Email", unsynced)

		exp_updates, exp_synced, _ = map_portal_payload_to_fields(payload, only_expiry=True)
		self.assertEqual(exp_updates, {"portal_expiry_date": datetime.date(2026, 12, 31)})
		self.assertEqual(exp_synced, ["Portal Expiry Date"])

		no_exp_updates, _, no_exp_unsynced = map_portal_payload_to_fields({"expiry_details": {"serial_data": {"org_name": "Ok"}}}, only_expiry=True)
		self.assertIsNone(no_exp_updates["portal_expiry_date"])
		self.assertIn("Portal Expiry Date", no_exp_unsynced)

	def test_fetch_portal_payload_falls_back_to_secondary_key(self):
		session = _FakeSession({
			"primary": _FakeResponse(200, {"expiry_details": {"serial_status": 0, "message": "Invalid key"}}),
			"secondary": _FakeResponse(200, {"expiry_details": {"serial_status": 1, "serial_data": {"org_name": "Ok"}}}),
		})
		res, _, err = fetch_portal_payload(session, "https://x.test/p", ["primary", "secondary"], "777")
		self.assertIsNotNone(res)
		self.assertEqual(len(session.calls), 2)
		self.assertEqual(res["expiry_details"]["serial_data"]["org_name"], "Ok")
		self.assertEqual(err, "Invalid key")

		empty_session = _FakeSession({
			"primary": _FakeResponse(200, {"expiry_details": {"serial_status": 1, "serial_data": {}}}),
		})
		empty_res, _, empty_err = fetch_portal_payload(empty_session, "https://x.test/p", ["primary"], "888")
		self.assertIsNone(empty_res)
		self.assertEqual(empty_err, "Serial not mapped or inactive in portal")

		down_session = _FakeSession({"primary": _FakeResponse(502, None)})
		down_res, down_raw, down_err = fetch_portal_payload(down_session, "https://x.test/p", ["primary"], "999")
		self.assertIsNone(down_res)
		self.assertIsNone(down_raw)
		self.assertEqual(down_err, "Portal API unreachable / timeout")

	def test_is_confirmed_moved_out_response(self):
		# Exact real Tally Portal "not tagged" response -> MOVED OUT
		self.assertTrue(is_confirmed_moved_out_response({
			"status_code": "T200",
			"status_message": "SUCCESS",
			"expiry_details": {"serial_status": 0, "serial_data": "This Serial Number is not tagged to you !"},
		}))
		self.assertTrue(is_confirmed_moved_out_response({"expiry_details": {"serial_status": 0, "serial_data": {}}}))
		# Rate-limit / auth / ambiguous empty response (no serial_status=0) -> must NOT mark MOVED OUT
		self.assertFalse(is_confirmed_moved_out_response(None))
		self.assertFalse(is_confirmed_moved_out_response({"message": "Too many requests"}))
		self.assertFalse(is_confirmed_moved_out_response({"expiry_details": {"serial_status": 1, "serial_data": {}}}))
		self.assertFalse(is_confirmed_moved_out_response({"expiry_details": {"serial_status": 0, "message": "Invalid API Key", "serial_data": {}}}))
		self.assertFalse(is_confirmed_moved_out_response({"expiry_details": {"serial_status": 0, "message": "Rate limit exceeded", "serial_data": {}}}))
		self.assertFalse(is_confirmed_moved_out_response({"expiry_details": {"serial_status": 1, "serial_data": {"org_name": "Ok"}}}))


class TestTallyRenewalRules(unittest.TestCase):
	def test_format_tally_version(self):
		self.assertEqual(format_tally_version("7.1"), "Tally Prime 7.1")
		self.assertEqual(format_tally_version("Prime 4.0"), "Tally Prime 4.0")
		self.assertEqual(format_tally_version("Tally Prime 5.0"), "Tally Prime 5.0")
		self.assertEqual(format_tally_version(""), "")

	def test_is_genuine_tally_serial(self):
		self.assertTrue(is_genuine_tally_serial("711000000"))
		self.assertTrue(is_genuine_tally_serial("711000000.0"))
		self.assertFalse(is_genuine_tally_serial("811000000"))
		self.assertFalse(is_genuine_tally_serial("711000001"))
		self.assertFalse(is_genuine_tally_serial("12345"))

	def test_extract_renewal_pi_and_prefix(self):
		self.assertEqual(extract_renewal_pi_and_prefix("HBS/PI/91957"), ("HBS/PI", 91957, None))
		self.assertEqual(extract_renewal_pi_and_prefix("HBS/PI/91957/A"), ("HBS/PI", 91957, "A"))
		self.assertEqual(extract_renewal_pi_and_prefix("91957"), ("HBS/PI", 91957, None))

	def test_compute_renewal_transition_rules(self):
		# 1. Typo edit (<= 90 days) must NOT touch previous_tss_expiry_date or crm_status
		self.assertEqual(
			compute_renewal_transition("2026-12-01", "2026-12-10", "PENDING", "PENDING", None, "2026-12-01"),
			{},
		)
		# 2. 2nd-year renewal (> 90 days, previous renewal > 30 days ago) MUST overwrite both
		self.assertEqual(
			compute_renewal_transition("2026-12-01", "2027-12-01", "SOLD", "SOLD", "2025-12-01", "2026-12-01"),
			{
				"previous_tss_expiry_date": "2026-12-01",
				"crm_status": "SOLD",
				"last_tss_renewal_date": "2026-12-01",
			},
		)
		# 3. Marked SOLD 3 days ago, then Portal/Excel syncs >90-day expiry: keep recent sale date
		self.assertEqual(
			compute_renewal_transition("2026-12-01", "2027-12-01", "SOLD", "SOLD", "2026-11-28", "2026-12-01"),
			{
				"previous_tss_expiry_date": "2026-12-01",
				"crm_status": "SOLD",
			},
		)
		# 4. Manual status change to SOLD stamps today unless user manually edited renewal date
		self.assertEqual(
			compute_renewal_transition("2026-12-01", "2026-12-01", "PENDING", "SOLD", "2025-12-01", "2026-12-01"),
			{"last_tss_renewal_date": "2026-12-01"},
		)
		self.assertEqual(
			compute_renewal_transition(
				"2026-12-01", "2026-12-01", "PENDING", "SOLD", "2026-11-15", "2026-12-01",
				last_renewal_manually_changed=True,
			),
			{},
		)


class TestCloudIpRdp(unittest.TestCase):
	def test_validate_rdp_host_valid_and_invalid(self):
		self.assertEqual(validate_rdp_host("103.59.181.46"), "103.59.181.46")
		self.assertEqual(validate_rdp_host(" Cloud33.Example.COM "), "cloud33.example.com")
		for bad in ("", "999.1.1.1", "a b", "evil.com/../x", "-bad.com", "host;calc"):
			with self.subTest(bad=bad):
				with self.assertRaises(ValueError):
					validate_rdp_host(bad)

	def test_validate_rdp_port_and_builders(self):
		self.assertEqual(validate_rdp_port(""), 3389)
		self.assertEqual(validate_rdp_port(None), 3389)
		self.assertEqual(validate_rdp_port("4489"), 4489)
		for bad in (0, 65536, -1, "abc", True):
			with self.subTest(bad=bad):
				with self.assertRaises(ValueError):
					validate_rdp_port(bad)

		self.assertEqual(build_rdp_url("103.59.181.46", ""), "myrdp://103.59.181.46:3389")
		self.assertEqual(build_rdp_url("cloud33.example.com", "4489"), "myrdp://cloud33.example.com:4489")
		rdp_text = build_rdp_file_content("103.59.181.46", 4489)
		self.assertIn("full address:s:103.59.181.46:4489", rdp_text)
		self.assertIn("prompt for credentials:i:1", rdp_text)

	def test_parse_rdp_url(self):
		self.assertEqual(parse_rdp_url("myrdp://103.59.181.46:4489"), ("103.59.181.46", 4489))
		self.assertEqual(parse_rdp_url("myrdp://cloud33.example.com"), ("cloud33.example.com", 3389))
		for bad in (
			"http://103.59.181.46:3389",
			"myrdp://user@103.59.181.46:3389",
			"myrdp://103.59.181.46:3389/evil",
			"myrdp://host;calc:3389",
		):
			with self.subTest(bad=bad):
				with self.assertRaises(ValueError):
					parse_rdp_url(bad)


if __name__ == "__main__":
	unittest.main()
