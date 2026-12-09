"""Workflow operations, bulk updates, follow-ups, takeover, and summaries for Hbs Tally Renewal."""

import json

import frappe
from frappe import _

from hbs_crm.hbs_crm.services.portal_sync import check_portal_record, get_tally_portal_credentials
from hbs_crm.hbs_crm.utils import (
	get_subordinates_from_hierarchy,
	is_admin_owner_or_manager,
	is_owner_or_admin,
)


def check_duplicate_renewal(serial=None, current_renewal_name=None):
	"""Check if a renewal already exists for the given Tally serial number, regardless of status."""
	if not serial or not str(serial).strip():
		return None

	raw_serial = str(serial).strip()
	clean_digits = "".join(filter(str.isdigit, raw_serial))
	if not clean_digits:
		return None

	params = {
		"serial_raw": raw_serial,
		"serial_clean": clean_digits,
	}
	where = "(tally_serial IN (%(serial_raw)s, %(serial_clean)s) OR tss_tally_serial IN (%(serial_raw)s, %(serial_clean)s))"

	if current_renewal_name and str(current_renewal_name).strip() and not str(current_renewal_name).startswith("new-"):
		where += " AND name != %(current_name)s"
		params["current_name"] = str(current_renewal_name).strip()

	duplicates = frappe.db.sql(
		f"""
		SELECT name, cc_acc_name, cc_contact, tally_serial, tss_tally_serial,
		       crm_ex_1, owner, creation, last_remarks_date, contact_on,
		       crm_status, crm_stage
		FROM `tabHbs Tally Renewal`
		WHERE {where}
		ORDER BY creation DESC
		LIMIT 1
		""",
		params,
		as_dict=True,
	)

	if not duplicates:
		return None

	dup = duplicates[0]
	exec_user = dup.get("crm_ex_1") or dup.get("owner")
	dup["executive_full_name"] = frappe.db.get_value("User", exec_user, "full_name") or exec_user
	dup["creation_date"] = frappe.utils.formatdate(dup.creation, "dd/MM/yyyy") if dup.creation else ""

	status = str(dup.get("crm_status") or "").strip().lower()
	stage = str(dup.get("crm_stage") or "").strip().lower()
	is_lost = status == "lost" or stage == "lost"
	is_pending = status == "pending"
	dup["is_lost"] = is_lost

	last_date = dup.get("last_remarks_date") or dup.get("contact_on") or dup.get("creation")
	if last_date:
		today = frappe.utils.getdate()
		last_d = frappe.utils.getdate(last_date)
		days_diff = frappe.utils.date_diff(today, last_d)
		dup["days_inactive"] = max(0, days_diff)
		dup["last_remarks_date_formatted"] = frappe.utils.formatdate(last_d, "dd/MM/yyyy")
	else:
		dup["days_inactive"] = 0
		dup["last_remarks_date_formatted"] = ""

	dup["is_inactive"] = is_lost or (is_pending and dup.get("days_inactive", 0) > 15)
	return dup


def take_over_renewal(renewal_name):
	"""Allow an executive to take over a dormant renewal, or revive a lost renewal."""
	if not renewal_name:
		frappe.throw(_("Renewal Name is required."), title=_("Invalid Request"))

	doc = frappe.get_doc("Hbs Tally Renewal", renewal_name)
	user = frappe.session.user

	if doc.crm_ex_1 == user:
		frappe.throw(_("You are already assigned as Executive 1 on this renewal."), title=_("Invalid Action"))

	status = str(doc.crm_status or "").strip().lower()
	stage = str(doc.crm_stage or "").strip().lower()
	is_lost = status == "lost" or stage == "lost"
	is_pending = status == "pending"

	if not is_lost:
		if not is_pending:
			frappe.throw(
				_("Only Lost renewals or Pending renewals inactive for more than 15 days can be taken over."),
				title=_("Invalid Status"),
			)
		last_date = doc.last_remarks_date or doc.contact_on or doc.creation
		days_diff = frappe.utils.date_diff(frappe.utils.getdate(), frappe.utils.getdate(last_date))
		if days_diff <= 15:
			frappe.throw(
				_("This renewal has active follow-ups ({0} days ago) and cannot be taken over.").format(days_diff),
				title=_("Renewal Active"),
			)
	else:
		days_diff = 0

	user_full_name = frappe.db.get_value("User", user, "full_name") or user
	old_exec = doc.crm_ex_1 or doc.owner or "Previous Executive"
	old_exec_name = frappe.db.get_value("User", old_exec, "full_name") or old_exec

	doc.crm_ex_1 = user
	if is_lost:
		doc.crm_status = "PENDING"
		doc.crm_stage = "IN FOLLOW-UP"

	doc.follow_up_date = frappe.utils.today()
	doc.follow_up_time = frappe.utils.nowtime()

	if is_lost:
		remark_text = f"⚡ Lost renewal revived & taken over by {user_full_name} ({user}) (Previous Executive: {old_exec_name})."
	else:
		remark_text = f"⚡ Renewal taken over by {user_full_name} ({user}) due to {days_diff} days inactivity (Previous Executive: {old_exec_name})."

	doc.append("custom_activities", {
		"user": user,
		"date_time": frappe.utils.now_datetime(),
		"remark": remark_text,
	})
	doc.last_remark = remark_text
	doc.last_remarks_date = frappe.utils.nowdate()
	doc.contact_on = doc.last_remarks_date
	doc.flags.in_takeover = True
	doc.flags.ignore_permissions = True
	frappe.flags.in_takeover = True
	try:
		doc.save(ignore_permissions=True)
	finally:
		frappe.flags.in_takeover = False
	frappe.db.set_value("Hbs Tally Renewal", doc.name, "owner", user)
	frappe.db.commit()

	msg = (
		_("Lost renewal #{0} has been successfully taken over and revived by you!").format(doc.name)
		if is_lost
		else _("Renewal #{0} has been successfully taken over by you!").format(doc.name)
	)
	return {"status": "success", "message": msg}


def log_follow_up(name, follow_up_date=None, remark=None, crm_status=None, crm_stage=None, crm_lost_remarks=None):
	"""Log a follow-up remark, activity timeline entry, and optional status/stage update."""
	from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import has_permission

	if not name:
		frappe.throw(_("Record name is required."))
	if not remark or not str(remark).strip():
		frappe.throw(_("Remark is required to log follow-up."))

	doc = frappe.get_doc("Hbs Tally Renewal", name)
	user = frappe.session.user
	if not is_owner_or_admin(user) and not has_permission(doc, "write", user):
		frappe.throw(_("You do not have permission to log follow-up on this renewal."), title=_("Permission Denied"))

	if follow_up_date:
		if frappe.utils.getdate(follow_up_date) < frappe.utils.getdate(frappe.utils.nowdate()):
			frappe.throw(
				_("Follow-up date cannot be smaller than current date ({0}).").format(frappe.utils.nowdate()),
				title=_("Invalid Follow-up Date"),
			)
		doc.follow_up_date = follow_up_date
	if crm_status:
		doc.crm_status = crm_status
	if crm_stage:
		doc.crm_stage = crm_stage
	if crm_lost_remarks is not None:
		doc.crm_lost_remarks = crm_lost_remarks
	elif crm_status == "Lost" and remark:
		doc.crm_lost_remarks = str(remark).strip()

	doc.last_remarks_date = frappe.utils.nowdate()
	doc.contact_on = doc.last_remarks_date
	doc.last_updated = frappe.utils.nowdate()

	user_email = frappe.session.user if frappe.session and frappe.session.user else "System"
	clean_rem = str(remark).strip()

	doc.append("custom_activities", {
		"user": user_email,
		"date_time": frappe.utils.now_datetime(),
		"remark": clean_rem,
	})
	doc.last_remark = clean_rem
	doc.remarks = ""
	doc.flags.remark_recorded = True
	doc.flags.recorded_remark_text = clean_rem
	doc.render_activity_html()
	if hasattr(doc, "render_old_remarks_html"):
		doc.render_old_remarks_html()
	doc.flags.in_follow_up = True
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return {"status": "success", "message": _("Follow-up logged successfully!")}


def assign_executive(name=None, names=None, executive_1=None, executive=None, executive_2=None):
	"""Assign executive directly on doc or multiple docs (Owner / Admin only)."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can assign executives."), title=_("Permission Denied"))

	updates = {}
	exec_val = executive_1 or executive
	if exec_val is not None:
		updates["crm_ex_1"] = exec_val
		updates["owner"] = exec_val
	if executive_2 is not None:
		updates["crm_executive"] = executive_2

	target_names = []
	if names:
		if isinstance(names, str):
			try:
				target_names = json.loads(names)
			except Exception:
				target_names = [names]
		elif isinstance(names, list):
			target_names = names
	elif name:
		target_names = [name]

	if updates and target_names:
		for n in target_names:
			frappe.db.set_value("Hbs Tally Renewal", n, updates, update_modified=True)
		frappe.db.commit()

	return {"status": "success", "message": _("Executive assigned successfully.")}


def bulk_update_renewal_fields(names, updates=None, remark=None, quote_item=None, clear_calling=0, skip_assigned_calling=0):
	"""Bulk or quick update fields on Hbs Tally Renewal records (Owner / Admin only)."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can update these records."), title=_("Permission Denied"))

	clear_calling_flag = frappe.utils.cint(clear_calling)
	skip_assigned_flag = frappe.utils.cint(skip_assigned_calling)

	target_names = []
	if names:
		if isinstance(names, str):
			try:
				target_names = json.loads(names)
			except Exception:
				target_names = [names]
		elif isinstance(names, list):
			target_names = names

	if not target_names:
		frappe.throw(_("No records selected to update."))

	update_dict = {}
	if updates:
		if isinstance(updates, str):
			try:
				updates = json.loads(updates)
			except Exception:
				updates = {}
		if isinstance(updates, dict):
			allowed_fields = {
				"crm_status", "crm_stage", "crm_ref",
				"follow_up_date", "last_remarks_date", "last_remark",
				"crm_ex_1", "crm_executive", "data_transfer_date", "last_tss_renewal_date",
				"calling_executive", "calling_visible_date",
			}
			for k, v in updates.items():
				if k in allowed_fields and v is not None and str(v).strip() != "":
					update_dict[k] = v

	if clear_calling_flag:
		update_dict["calling_executive"] = None
		update_dict["calling_visible_date"] = None

	remark_text = str(remark).strip() if remark else ""
	quote_item = str(quote_item).strip() if quote_item else ""
	if not update_dict and not remark_text and not quote_item:
		frappe.throw(_("Please provide at least one field value, quote item, or remark to update."))

	prod = None
	if quote_item:
		if frappe.db.exists("Hbs Product", quote_item):
			prod = frappe.db.get_value(
				"Hbs Product",
				quote_item,
				["name", "item_name", "rate", "tax", "hsn", "description"],
				as_dict=True,
			)
		else:
			prod = frappe.db.get_value(
				"Hbs Product",
				{"item_name": quote_item},
				["name", "item_name", "rate", "tax", "hsn", "description"],
				as_dict=True,
			)
		if not prod:
			frappe.throw(_("Selected Quote Product {0} not found.").format(quote_item))

	active_assigned_set = set()
	if skip_assigned_flag and not clear_calling_flag and ("calling_executive" in update_dict or "calling_visible_date" in update_dict):
		active_rows = frappe.db.sql(
			"""
			SELECT name FROM `tabHbs Tally Renewal`
			WHERE name IN %s
			  AND IFNULL(calling_executive, '') != ''
			  AND calling_visible_date IS NOT NULL
			  AND calling_visible_date > %s
			""",
			(tuple(target_names), frappe.utils.today()),
			as_dict=True,
		)
		active_assigned_set = {str(r.name) for r in active_rows}

	updated_records = 0
	skipped_assigned = 0

	for name in target_names:
		row_updates = dict(update_dict)
		if str(name) in active_assigned_set:
			row_updates.pop("calling_executive", None)
			row_updates.pop("calling_visible_date", None)
			skipped_assigned += 1
			if not row_updates and not remark_text and not quote_item:
				continue

		if remark_text or quote_item:
			doc = frappe.get_doc("Hbs Tally Renewal", name)
			for k, v in row_updates.items():
				setattr(doc, k, v)
			if "crm_ex_1" in row_updates:
				doc.owner = row_updates["crm_ex_1"]

			if quote_item and prod:
				doc.set("items", [])
				rate = frappe.utils.flt(prod.rate) or 0
				tax_pct = frappe.utils.flt(prod.tax) or 0
				tax_amt = (rate * tax_pct) / 100.0
				amount = rate + tax_amt
				doc.append("items", {
					"item_name": prod.name,
					"description": prod.description or "",
					"qty": 1,
					"rate": rate,
					"tax": tax_pct,
					"tax_amount": tax_amt,
					"hsn": prod.hsn or "",
					"discount_amount": 0,
					"amount": amount,
				})
				doc.calculate_totals()

			if remark_text:
				if doc.crm_status == "Lost":
					doc.crm_lost_remarks = remark_text
				if "last_remarks_date" not in update_dict:
					doc.last_remarks_date = frappe.utils.nowdate()
				doc.contact_on = doc.last_remarks_date

				user_email = frappe.session.user if frappe.session and frappe.session.user else "System"
				doc.append("custom_activities", {
					"user": user_email,
					"date_time": frappe.utils.now_datetime(),
					"remark": remark_text,
				})
				doc.last_remark = update_dict["last_remark"] if "last_remark" in update_dict else remark_text
				doc.render_activity_html()
				if hasattr(doc, "render_old_remarks_html"):
					doc.render_old_remarks_html()
			else:
				if "last_remarks_date" in update_dict:
					doc.contact_on = update_dict["last_remarks_date"]
				elif "last_remark" in update_dict and "last_remarks_date" not in update_dict:
					doc.last_remarks_date = frappe.utils.nowdate()
					doc.contact_on = doc.last_remarks_date

			doc.last_updated = frappe.utils.nowdate()
			doc.flags.in_follow_up = True
			doc.save(ignore_permissions=True)
		else:
			doc_updates = dict(row_updates)
			if "crm_ex_1" in doc_updates:
				doc_updates["owner"] = doc_updates["crm_ex_1"]
			if "last_remarks_date" in doc_updates:
				doc_updates["contact_on"] = doc_updates["last_remarks_date"]
			elif "last_remark" in doc_updates and "last_remarks_date" not in doc_updates:
				doc_updates["last_remarks_date"] = frappe.utils.nowdate()
				doc_updates["contact_on"] = doc_updates["last_remarks_date"]
			if (doc_updates.get("crm_status") or "").strip().lower() in ("sold", "won", "renewed", "closed - won"):
				if "last_tss_renewal_date" not in doc_updates:
					doc_updates["last_tss_renewal_date"] = frappe.utils.today()
			doc_updates["last_updated"] = frappe.utils.nowdate()
			frappe.db.set_value("Hbs Tally Renewal", name, doc_updates, update_modified=True)
		updated_records += 1

		if "data_transfer_date" in row_updates:
			try:
				from hbs_crm.hbs_crm.activity_logger import log_executive_activity

				party = frappe.db.get_value("Hbs Tally Renewal", name, ["cc_acc_name", "portal_acc_name"], as_dict=True)
				p_name = (party.cc_acc_name or party.portal_acc_name) if party else None
				details_msg = f"Data transfer date set to {row_updates['data_transfer_date']}."
				if row_updates.get("crm_ex_1"):
					details_msg += f" Assigned Executive 1: {row_updates['crm_ex_1']}."
				if row_updates.get("crm_executive"):
					details_msg += f" Executive 2: {row_updates['crm_executive']}."
				log_executive_activity(
					reference_doctype="Hbs Tally Renewal",
					reference_name=name,
					activity_type="Data Transferred",
					details=details_msg,
					user=user,
					party_name=p_name,
				)
			except Exception:
				pass

	frappe.db.commit()
	msg = _("Successfully updated {0} record(s).").format(updated_records)
	if skipped_assigned:
		msg += " " + _("Skipped calling re-assignment on {0} already-assigned record(s).").format(skipped_assigned)
	return {
		"status": "success",
		"message": msg,
		"updated_count": updated_records,
		"skipped_assigned": skipped_assigned,
	}


def get_calling_distribution_summary(selected_names=None):
	"""Return active calling assignment counts per executive, plus conflicts for selected_names."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		role_type = frappe.db.get_value("Hbs User Hierarchy", {"user": user}, "role_type")
		if role_type not in ("Manager", "Owner"):
			frappe.throw(_("Permission Denied"), frappe.PermissionError)

	from hbs_crm.hbs_crm.calling_workspace_api import get_calling_exec_summary

	today = frappe.utils.today()
	rows = get_calling_exec_summary(
		"COALESCE(r.isdeleted, 0) = 0 AND IFNULL(r.calling_executive, '') != '' AND r.calling_visible_date IS NOT NULL AND r.calling_visible_date > %s",
		[today],
	)

	conflicts = []
	names_list = []
	if selected_names:
		if isinstance(selected_names, str):
			try:
				names_list = json.loads(selected_names)
			except Exception:
				names_list = []
		elif isinstance(selected_names, list):
			names_list = selected_names

	if names_list:
		conflicts = frappe.db.sql(
			"""
			SELECT
				r.calling_executive as executive,
				COALESCE(u.full_name, r.calling_executive) as full_name,
				COUNT(1) as count
			FROM `tabHbs Tally Renewal` r
			LEFT JOIN `tabUser` u ON u.name = r.calling_executive
			WHERE r.name IN %s
			  AND IFNULL(r.calling_executive, '') != ''
			  AND r.calling_visible_date IS NOT NULL
			  AND r.calling_visible_date > %s
			GROUP BY r.calling_executive, u.full_name
			ORDER BY count DESC
			""",
			(tuple(names_list), today),
			as_dict=True,
		)

	return {"summary": rows, "conflicts": conflicts}


def check_selected_portal(names):
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can sync Tally Portal API."), title=_("Permission Denied"))

	if isinstance(names, str):
		names = json.loads(names)
	if not names:
		return {"status": "info", "message": _("No records selected.")}

	records = frappe.get_all("Hbs Tally Renewal", filters={"name": ["in", names]}, fields=["name", "crm_ref"])
	valid_statuses = {"ACTIVE", "MOVED OUT"}
	to_sync = [r.name for r in records if (r.crm_ref or "").strip().upper() in valid_statuses]
	skipped = len(names) - len(to_sync)

	if not to_sync:
		return {
			"status": "info",
			"message": _("No selected records have Reference Status as Active or Moved Out ({0} skipped).").format(skipped),
			"success_count": 0,
			"failed_count": 0,
			"skipped_count": skipped,
			"total_fields_updated": 0,
		}

	get_tally_portal_credentials()
	success = 0
	failed = 0
	total_fields_updated = 0
	for name in to_sync:
		try:
			res = check_portal_record(name)
			if res and res.get("status") == "success":
				success += 1
				total_fields_updated += res.get("synced_count", 0)
			else:
				failed += 1
		except Exception:
			failed += 1

	msg = _("Portal sync completed! {0} records updated ({1} fields populated), {2} failed.").format(success, total_fields_updated, failed)
	if skipped > 0:
		msg += _(" {0} records skipped (Reference Status not Active or Moved Out).").format(skipped)

	return {
		"status": "success",
		"message": msg,
		"success_count": success,
		"failed_count": failed,
		"skipped_count": skipped,
		"total_fields_updated": total_fields_updated,
	}


def get_all_portal_sync_candidates():
	"""Return all Hbs Tally Renewal records eligible for Tally Portal API sync."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can sync Tally Portal API."), title=_("Permission Denied"))

	valid_statuses = ("ACTIVE", "MOVED OUT", "Active", "Moved Out", "active", "moved out")
	return frappe.get_all(
		"Hbs Tally Renewal",
		filters={"tally_serial": ["is", "set"], "crm_ref": ["in", valid_statuses]},
		pluck="name",
		limit_page_length=0,
		order_by="creation desc",
	)


def sync_all_portal_records():
	"""Sync all Hbs Tally Renewal records that have a tally_serial."""
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user):
		frappe.throw(_("Only Owner and Administrator can sync Tally Portal API."), title=_("Permission Denied"))

	get_tally_portal_credentials()
	records = frappe.get_all("Hbs Tally Renewal", filters={"tally_serial": ["is", "set"]}, pluck="name")
	if not records:
		return {"status": "info", "message": _("No records found with Tally Serial Number.")}

	success = 0
	failed = 0
	total_fields_updated = 0
	for r_name in records:
		try:
			res = check_portal_record(r_name)
			if res and res.get("status") == "success":
				success += 1
				total_fields_updated += res.get("synced_count", 0)
			else:
				failed += 1
		except Exception:
			failed += 1

	return {
		"status": "success",
		"message": _("Portal sync completed! {0} records updated ({1} fields populated), {2} failed/moved out.").format(
			success, total_fields_updated, failed
		),
		"success_count": success,
		"failed_count": failed,
		"total_fields_updated": total_fields_updated,
	}


def get_overdue_renewal_summary():
	"""Return count and cutoff date of active renewals with no follow-up for >= 10 days and expiry on/before current month end."""
	user = frappe.session.user
	cutoff_date = frappe.utils.add_days(frappe.utils.nowdate(), -10)
	month_end = frappe.utils.get_last_day(frappe.utils.nowdate())
	is_admin_mgr = is_admin_owner_or_manager(user)

	if is_admin_mgr:
		count = frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabHbs Tally Renewal`
			WHERE UPPER(TRIM(COALESCE(crm_status, ''))) = 'PENDING'
			  AND acc_expiry_date IS NOT NULL AND acc_expiry_date <= %s
			  AND (
				(last_remarks_date IS NOT NULL AND last_remarks_date <= %s)
				OR (last_remarks_date IS NULL AND DATE(creation) <= %s)
			  )
			""",
			(month_end, cutoff_date, cutoff_date),
		)[0][0]
	else:
		subordinates = get_subordinates_from_hierarchy(user)
		team = tuple(set([user] + subordinates))
		count = frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabHbs Tally Renewal`
			WHERE UPPER(TRIM(COALESCE(crm_status, ''))) = 'PENDING'
			  AND (crm_ex_1 IN %s OR owner IN %s)
			  AND acc_expiry_date IS NOT NULL AND acc_expiry_date <= %s
			  AND (
				(last_remarks_date IS NOT NULL AND last_remarks_date <= %s)
				OR (last_remarks_date IS NULL AND DATE(creation) <= %s)
			  )
			""",
			(team, team, month_end, cutoff_date, cutoff_date),
		)[0][0]

	return {
		"count": count or 0,
		"cutoff_date": cutoff_date,
		"month_end": str(month_end),
		"is_admin_or_manager": is_admin_mgr,
	}


def get_expiring_soon_renewal_summary():
	"""Return count, start date, and end date of unsold renewals expiring in the rolling next 7 days."""
	user = frappe.session.user
	today = frappe.utils.nowdate()
	next_7_days = frappe.utils.add_days(today, 7)
	is_admin_mgr = is_admin_owner_or_manager(user)
	sold_statuses = ("sold", "won", "closed - won", "renewed")

	if is_admin_mgr:
		count = frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabHbs Tally Renewal`
			WHERE COALESCE(isdeleted, 0) = 0
			  AND LOWER(TRIM(COALESCE(crm_status, ''))) NOT IN %s
			  AND acc_expiry_date IS NOT NULL
			  AND acc_expiry_date BETWEEN %s AND %s
			""",
			(sold_statuses, today, next_7_days),
		)[0][0]
	else:
		subordinates = get_subordinates_from_hierarchy(user)
		team = tuple(set([user] + subordinates))
		count = frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabHbs Tally Renewal`
			WHERE COALESCE(isdeleted, 0) = 0
			  AND LOWER(TRIM(COALESCE(crm_status, ''))) NOT IN %s
			  AND (crm_ex_1 IN %s OR crm_executive IN %s OR owner IN %s)
			  AND acc_expiry_date IS NOT NULL
			  AND acc_expiry_date BETWEEN %s AND %s
			""",
			(sold_statuses, team, team, team, today, next_7_days),
		)[0][0]

	return {
		"count": count or 0,
		"start_date": str(today),
		"end_date": str(next_7_days),
		"is_admin_or_manager": is_admin_mgr,
	}
