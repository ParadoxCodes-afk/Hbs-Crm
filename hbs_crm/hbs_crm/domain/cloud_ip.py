"""Pure domain logic for Cloud IP RAM allocation and field diffing (zero framework imports)."""

from dataclasses import dataclass
import re
from typing import Any, Mapping, Sequence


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


def compute_ram_summary(master_total: Any, client_rows: Sequence[Mapping[str, Any]]) -> RamSummary:
	"""Compute Used RAM and Pending RAM for an IP Master across its linked client rows."""
	total_gb = round(parse_ram_gb(master_total), 2)
	used_gb = round(
		sum(parse_ram_gb(r.get("total_ram")) + parse_ram_gb(r.get("extra_ram")) for r in client_rows),
		2,
	)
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
