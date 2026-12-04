"""Pure domain logic for Cloud IP RAM allocation and field diffing (zero framework imports)."""

from dataclasses import dataclass
import ipaddress
import re
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse


_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_ALL_DIGITS_RE = re.compile(r"^\d+$")


@dataclass(frozen=True)
class RamSummary:
	master_total_gb: float
	used_gb: float
	pending_gb: float


def parse_ram_gb(val: Any) -> float:
	"""Extract numeric GB value from strings like '16 GB', '4.5GB', or '16'."""
	if val is None or val == "":
		return 0.0
	if isinstance(val, (int, float)):
		return float(val)
	match = re.search(r"[-+]?\d*\.?\d+", str(val))
	return float(match.group(0)) if match else 0.0


def parse_numeric_users(val: Any) -> float:
	"""Return numeric user count if val is a pure number, else 0.0 (e.g. 'Terminated' -> 0.0)."""
	if val is None or val == "":
		return 0.0
	if isinstance(val, (int, float)):
		return float(val)
	try:
		return float(str(val).strip())
	except ValueError:
		return 0.0


def compute_ram_summary(master_total: Any, client_rows: Sequence[Mapping[str, Any]]) -> RamSummary:
	"""Compute Used RAM (Users + Extra RAM) and Pending RAM for an IP Master across active client rows."""
	total_gb = round(parse_ram_gb(master_total), 2)
	used_gb = 0.0
	for r in client_rows:
		status = str(r.get("status") or "").strip().lower()
		if status == "terminated":
			continue
		used_gb += parse_numeric_users(r.get("no_of_users")) + parse_ram_gb(r.get("extra_ram"))
	used_gb = round(used_gb, 2)
	pending_gb = round(total_gb - used_gb, 2)
	return RamSummary(master_total_gb=total_gb, used_gb=used_gb, pending_gb=pending_gb)


def compute_field_diffs(
	before: Mapping[str, Any],
	after: Mapping[str, Any],
	tracked_fields: Sequence[tuple[str, str]],
) -> list[str]:
	"""Return formatted 'Label: old → new' strings for every changed field."""
	diffs: list[str] = []
	for fieldname, label in tracked_fields:
		old_val = str(before.get(fieldname) or "").strip()
		new_val = str(after.get(fieldname) or "").strip()
		if old_val != new_val:
			diffs.append(f"{label}: {old_val or '—'} → {new_val or '—'}")
	return diffs


def validate_rdp_host(raw_host: Any) -> str:
	"""Validate and normalize an IPv4 address or RFC-1123 hostname for RDP launch."""
	host = str(raw_host or "").strip().lower()
	if not host or len(host) > 253:
		raise ValueError("Host must be between 1 and 253 characters.")
	if any(ch.isspace() for ch in host):
		raise ValueError("Host must not contain whitespace.")

	# If all labels are digits, it must be a valid IPv4 address (rejects e.g. 999.1.1.1).
	labels = host.split(".")
	if all(_ALL_DIGITS_RE.match(lbl) for lbl in labels):
		try:
			return str(ipaddress.IPv4Address(host))
		except ValueError as exc:
			raise ValueError(f"Invalid IPv4 address: {host}") from exc

	if any(not _HOSTNAME_LABEL_RE.match(lbl) for lbl in labels):
		raise ValueError(f"Invalid hostname: {host}")
	if _ALL_DIGITS_RE.match(labels[-1]):
		raise ValueError(f"Invalid hostname TLD: {host}")
	return host


def validate_rdp_port(raw_port: Any, default: int = 3389) -> int:
	"""Validate an RDP TCP port (1..65535); blank values fall back to default."""
	if raw_port is None or str(raw_port).strip() == "":
		port = default
	elif isinstance(raw_port, bool):
		raise ValueError("Invalid port.")
	else:
		text = str(raw_port).strip()
		if not _ALL_DIGITS_RE.match(text):
			raise ValueError(f"Port must be an integer: {text}")
		port = int(text)
	if not (1 <= port <= 65535):
		raise ValueError(f"Port must be between 1 and 65535: {port}")
	return port


def build_rdp_url(raw_host: Any, raw_port: Any = None) -> str:
	"""Return a validated myrdp://HOST:PORT URI."""
	host = validate_rdp_host(raw_host)
	port = validate_rdp_port(raw_port)
	return f"myrdp://{host}:{port}"


def build_rdp_file_content(raw_host: Any, raw_port: Any = None) -> str:
	"""Return Windows .rdp file content with validated full address:s:HOST:PORT."""
	host = validate_rdp_host(raw_host)
	port = validate_rdp_port(raw_port)
	return (
		f"full address:s:{host}:{port}\r\n"
		"prompt for credentials:i:1\r\n"
		"screen mode id:i:2\r\n"
	)


def parse_rdp_url(url: str) -> tuple[str, int]:
	"""Parse and strictly re-validate a myrdp://HOST[:PORT] URL."""
	parsed = urlparse(str(url or "").strip())
	if parsed.scheme.lower() != "myrdp":
		raise ValueError("Unsupported URL scheme.")
	if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
		raise ValueError("Unexpected path or query in myrdp URL.")
	if parsed.username or parsed.password:
		raise ValueError("Credentials are not allowed in myrdp URL.")
	host = validate_rdp_host(parsed.hostname)
	port = validate_rdp_port(parsed.port)
	return host, port
