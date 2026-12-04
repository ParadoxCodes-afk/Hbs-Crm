"""Windows myrdp:// protocol launcher for HBS Cloud IP Sheet.

Receives a `myrdp://HOST:PORT` URI, strictly re-validates host and port,
and opens Windows Remote Desktop Connection (`mstsc /v:HOST:PORT`).
"""

import ipaddress
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlparse


_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_ALL_DIGITS_RE = re.compile(r"^\d+$")


def validate_host(raw_host: str | None) -> str:
	host = str(raw_host or "").strip().lower()
	if not host or len(host) > 253 or any(ch.isspace() for ch in host):
		raise ValueError("Invalid host.")
	labels = host.split(".")
	if all(_ALL_DIGITS_RE.match(lbl) for lbl in labels):
		return str(ipaddress.IPv4Address(host))
	if any(not _HOSTNAME_LABEL_RE.match(lbl) for lbl in labels) or _ALL_DIGITS_RE.match(labels[-1]):
		raise ValueError(f"Invalid hostname: {host}")
	return host


def validate_port(raw_port: int | str | None, default: int = 3389) -> int:
	if raw_port is None or str(raw_port).strip() == "":
		port = default
	else:
		text = str(raw_port).strip()
		if not _ALL_DIGITS_RE.match(text):
			raise ValueError(f"Invalid port: {text}")
		port = int(text)
	if not (1 <= port <= 65535):
		raise ValueError(f"Port out of range: {port}")
	return port


def parse_myrdp_uri(uri: str) -> tuple[str, int]:
	parsed = urlparse(str(uri or "").strip())
	if parsed.scheme.lower() != "myrdp":
		raise ValueError("Unsupported URL scheme.")
	if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
		raise ValueError("Unexpected path or query in myrdp URL.")
	if parsed.username or parsed.password:
		raise ValueError("Credentials are not allowed in myrdp URL.")
	return validate_host(parsed.hostname), validate_port(parsed.port)


def launch_mstsc(uri: str) -> subprocess.Popen:
	"""Open mstsc /edit with a temp .rdp file so Computer is filled without auto-connecting."""
	host, port = parse_myrdp_uri(uri)
	fd, tmp_path = tempfile.mkstemp(prefix="hbs-rdp-", suffix=".rdp")
	try:
		with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
			f.write(
				f"full address:s:{host}:{port}\r\n"
				"prompt for credentials:i:1\r\n"
				"screen mode id:i:2\r\n"
			)
	except Exception:
		Path(tmp_path).unlink(missing_ok=True)
		raise
	return subprocess.Popen(["mstsc", "/edit", tmp_path])


if __name__ == "__main__":
	if len(sys.argv) < 2:
		sys.exit(1)
	try:
		launch_mstsc(sys.argv[1])
	except Exception:
		sys.exit(1)
