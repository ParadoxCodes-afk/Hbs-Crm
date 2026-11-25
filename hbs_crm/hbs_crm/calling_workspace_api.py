import frappe
from frappe import _
from frappe.utils import cint, today, nowdate, getdate
from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import is_owner_or_admin


def _is_calling_manager(user):
	if is_owner_or_admin(user):
		return True
	role_type = frappe.db.get_value("Hbs User Hierarchy", {"user": user}, "role_type")
	return role_type in ("Manager", "Owner")


def _assert_calling_access(doc, user):
	"""Verify that `user` is a manager/owner or the active assigned calling_executive."""
	if _is_calling_manager(user):
		return
	if not doc.calling_executive or doc.calling_executive != user:
		frappe.throw(_("You are not assigned to this calling record."), frappe.PermissionError)
	if not doc.calling_visible_date or str(doc.calling_visible_date) <= today():
		frappe.throw(
			_("Visibility window for this calling record has closed."),
			frappe.PermissionError,
		)


def get_calling_exec_summary(where_sql, params):
	"""Return per-executive calling counts for the given SQL WHERE clause."""
	return frappe.db.sql(
		f"""
		SELECT
			r.calling_executive AS executive,
			COALESCE(u.full_name, r.calling_executive) AS full_name,
			COUNT(1) AS active_count,
			SUM(CASE WHEN COALESCE(LOWER(r.crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new') THEN 1 ELSE 0 END) AS pending_count,
			SUM(CASE WHEN LOWER(COALESCE(r.crm_status, '')) IN ('sold', 'won', 'renewed', 'closed - won') THEN 1 ELSE 0 END) AS sold_count,
			SUM(CASE WHEN LOWER(COALESCE(r.crm_status, '')) IN ('lost', 'not interested', 'closed - lost') THEN 1 ELSE 0 END) AS lost_count
		FROM `tabHbs Tally Renewal` r
		LEFT JOIN `tabUser` u ON u.name = r.calling_executive
		WHERE {where_sql}
		GROUP BY r.calling_executive, u.full_name
		ORDER BY active_count DESC
		""",
		tuple(params),
		as_dict=True,
	)


@frappe.whitelist()
def get_calling_workspace_data(
	calling_executive=None,
	crm_status=None,
	search=None,
	include_expired=0,
	page=1,
	limit=100,
):
	"""Fetch distributed calling records and per-executive distribution summary."""
	user = frappe.session.user
	is_mgr = _is_calling_manager(user)
	cur_date = today()
	show_expired = is_mgr and cint(include_expired) == 1

	base_conds = [
		"COALESCE(r.isdeleted, 0) = 0",
		"IFNULL(r.calling_executive, '') != ''",
		"r.calling_visible_date IS NOT NULL",
	]
	base_params = []

	if not show_expired:
		base_conds.append("r.calling_visible_date > %s")
		base_params.append(cur_date)

	if not is_mgr:
		base_conds.append("r.calling_executive = %s")
		base_params.append(user)

	# Per-executive summary cards (visible to managers/owners)
	executive_summary = get_calling_exec_summary(" AND ".join(base_conds), base_params) if is_mgr else []

	# Row-level filters
	conds = list(base_conds)
	params = list(base_params)

	if is_mgr and calling_executive:
		conds.append("r.calling_executive = %s")
		params.append(calling_executive)

	if crm_status:
		st_l = str(crm_status).strip().lower()
		if crm_status == "__PENDING__" or st_l == "pending":
			conds.append("COALESCE(LOWER(r.crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new')")
		elif st_l == "sold":
			conds.append("LOWER(COALESCE(r.crm_status, '')) IN ('sold', 'won', 'renewed', 'closed - won')")
		elif st_l == "lost":
			conds.append("LOWER(COALESCE(r.crm_status, '')) IN ('lost', 'not interested', 'closed - lost')")
		else:
			conds.append("r.crm_status = %s")
			params.append(crm_status)

	if search and str(search).strip():
		like = f"%{str(search).strip()}%"
		conds.append(
			"("
			"COALESCE(r.cc_acc_name, '') LIKE %s OR "
			"COALESCE(r.portal_acc_name, '') LIKE %s OR "
			"COALESCE(r.tss_tally_serial, '') LIKE %s OR "
			"COALESCE(r.tally_serial, '') LIKE %s OR "
			"COALESCE(r.cc_mobile, '') LIKE %s OR "
			"COALESCE(r.portal_mobile, '') LIKE %s OR "
			"COALESCE(r.cc_phone, '') LIKE %s OR "
			"COALESCE(r.portal_phone, '') LIKE %s"
			")"
		)
		params.extend([like] * 8)

	where_clause = " AND ".join(conds)
	page_num = max(1, cint(page))
	page_size = min(200, max(10, cint(limit)))
	offset = (page_num - 1) * page_size

	total_count = frappe.db.sql(
		f"SELECT COUNT(1) FROM `tabHbs Tally Renewal` r WHERE {where_clause}",
		tuple(params),
	)[0][0]

	rows = frappe.db.sql(
		f"""
		SELECT
			r.name,
			COALESCE(NULLIF(r.cc_acc_name, ''), r.portal_acc_name, '-') AS party_name,
			COALESCE(NULLIF(r.tss_tally_serial, ''), r.tally_serial, '-') AS serial_no,
			COALESCE(NULLIF(r.license, ''), r.flavour, '-') AS license,
			COALESCE(NULLIF(r.tally_version, ''), r.product_ver, r.release, '-') AS tally_version,
			COALESCE(NULLIF(r.cc_contact, ''), r.portal_contact, '-') AS contact_person,
			COALESCE(NULLIF(r.cc_mobile, ''), NULLIF(r.portal_mobile, ''), '') AS mobile,
			COALESCE(NULLIF(r.cc_phone, ''), NULLIF(r.portal_phone, ''), '') AS phone,
			COALESCE(NULLIF(r.cc_email, ''), r.portal_email, '') AS email_id,
			r.acc_expiry_date,
			r.portal_expiry_date,
			COALESCE(r.acc_expiry_date, r.portal_expiry_date) AS expiry_date,
			r.mau,
			r.qau,
			r.crm_priority,
			r.rfm_segment,
			r.crm_ref,
			r.crm_ex_1,
			r.crm_stage,
			r.calling_executive,
			COALESCE(u.full_name, r.calling_executive) AS calling_executive_name,
			r.calling_visible_date,
			CASE WHEN r.calling_visible_date <= %s THEN 1 ELSE 0 END AS is_expired,
			COALESCE(NULLIF(r.crm_status, ''), 'PENDING') AS crm_status,
			r.follow_up_date,
			r.last_remark,
			r.last_remarks_date
		FROM `tabHbs Tally Renewal` r
		LEFT JOIN `tabUser` u ON u.name = r.calling_executive
		WHERE {where_clause}
		ORDER BY r.calling_visible_date ASC, COALESCE(r.acc_expiry_date, r.portal_expiry_date) ASC, r.modified DESC
		LIMIT %s OFFSET %s
		""",
		tuple([cur_date] + params + [page_size, offset]),
		as_dict=True,
	)

	return {
		"is_manager": is_mgr,
		"today": cur_date,
		"executive_summary": executive_summary,
		"rows": rows,
		"total_count": total_count,
		"page": page_num,
		"limit": page_size,
	}


@frappe.whitelist()
def update_calling_record(name, crm_status=None, crm_stage=None, follow_up_date=None, remark=None):
	"""Update CRM status, stage, follow-up date, and/or log remark from the Calling Workspace."""
	if not name:
		frappe.throw(_("Record ID is required."))

	user = frappe.session.user
	doc = frappe.get_doc("Hbs Tally Renewal", name)
	_assert_calling_access(doc, user)

	changed = False
	if crm_status is not None and str(crm_status).strip() != "":
		doc.crm_status = str(crm_status).strip()
		changed = True

	if crm_stage is not None and str(crm_stage).strip() != "":
		doc.crm_stage = str(crm_stage).strip()
		changed = True

	if follow_up_date is not None:
		clean_fup = str(follow_up_date).strip()
		if clean_fup:
			doc.follow_up_date = getdate(clean_fup)
			changed = True

	remark_text = str(remark).strip() if remark else ""
	if remark_text:
		doc.remarks = remark_text
		doc.last_remarks_date = nowdate()
		doc.contact_on = doc.last_remarks_date
		if (doc.crm_status or "").strip().lower() == "lost":
			doc.crm_lost_remarks = remark_text
		changed = True

	if not changed:
		frappe.throw(_("No changes provided."))

	doc.last_updated = nowdate()
	doc.flags.in_follow_up = True
	doc.flags.in_calling_workspace = True
	doc.save(ignore_permissions=True)
	frappe.db.commit()

	return {
		"status": "success",
		"name": doc.name,
		"crm_status": doc.crm_status,
		"follow_up_date": doc.follow_up_date,
		"last_remark": doc.last_remark,
		"last_remarks_date": doc.last_remarks_date,
	}


@frappe.whitelist()
def get_calling_record_history(name):
	"""Return activity/remark history for a distributed calling record."""
	if not name:
		frappe.throw(_("Record ID is required."))

	user = frappe.session.user
	doc = frappe.get_doc("Hbs Tally Renewal", name)
	_assert_calling_access(doc, user)

	activities = []
	for row in reversed(doc.get("custom_activities") or []):
		activities.append({
			"user": row.user or "Executive",
			"date_time": str(row.date_time) if row.date_time else "",
			"remark": row.remark or "",
		})

	return {
		"name": doc.name,
		"party_name": doc.cc_acc_name or doc.portal_acc_name or "-",
		"serial_no": doc.tss_tally_serial or doc.tally_serial or "-",
		"crm_status": doc.crm_status or "PENDING",
		"last_remark": doc.last_remark or "",
		"activities": activities,
	}
