"""Strategy registry for Executive Dashboard drill-down queries."""

from dataclasses import dataclass
import frappe
from frappe.utils import cint, flt


TSS_EXEC_FILTER = (
	"(crm_ex_1 IN %s OR (crm_executive IN %s AND "
	"(LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' "
	"OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))"
)
LEAD_EXEC_FILTER = "(executive_1 IN %s OR executive_2 IN %s OR executive_3 IN %s)"
OUT_EXEC_FILTER = "(executive_1 IN %s OR executive_2 IN %s)"


@dataclass(frozen=True)
class SimpleDrilldownSpec:
	doctype: str
	table: str
	columns: list[str]
	select_sql: str
	order_by: str
	base_conds: tuple[str, ...]
	date_mode: str = "none"  # "none" | "range" | "won" | "old" | "range_only_first"
	exec_scope: str = "lead"  # "lead" | "tss" | "out"
	count_total: bool = False
	group_by: str = ""
	default_filters: dict | None = None


SIMPLE_STRATEGIES: dict[str, SimpleDrilldownSpec] = {
	"leads_won": SimpleDrilldownSpec(
		doctype="Hbs Crm Lead",
		table="`tabHbs Crm Lead`",
		columns=["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "PI Number", "Quotation Date", "Deal Value", "Status"],
		select_sql="name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, pi_number, quotation_date, final_total as deal_value, status",
		order_by="modified DESC",
		base_conds=("LOWER(status) = 'won'", "DATE(COALESCE(modified, creation)) BETWEEN %s AND %s", "docstatus < 2"),
		date_mode="range",
		exec_scope="lead",
		default_filters={"status": "Won"},
	),
	"leads_pending": SimpleDrilldownSpec(
		doctype="Hbs Crm Lead",
		table="`tabHbs Crm Lead`",
		columns=["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Follow-up Date", "Status", "Last Remark"],
		select_sql="name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, follow_up_date, status, last_remark",
		order_by="modified DESC",
		base_conds=("LOWER(status) IN ('open', 'pending', 'in progress', 'follow up', 'contacted', 'draft', 'new')", "docstatus < 2"),
		exec_scope="lead",
	),
	"leads_overdue": SimpleDrilldownSpec(
		doctype="Hbs Crm Lead",
		table="`tabHbs Crm Lead`",
		columns=["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Follow-up Date", "Overdue Days", "Status", "Last Remark"],
		select_sql="name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, follow_up_date, DATEDIFF(CURDATE(), DATE_ADD(follow_up_date, INTERVAL 10 DAY)) as overdue_days, status, last_remark",
		order_by="follow_up_date ASC",
		base_conds=("DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE()", "status NOT IN ('Won', 'Lost', 'Cancelled', 'Closed')", "docstatus < 2"),
		exec_scope="lead",
	),
	"leads_generated": SimpleDrilldownSpec(
		doctype="Hbs Crm Lead",
		table="`tabHbs Crm Lead`",
		columns=["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Created On", "Status", "Last Remark"],
		select_sql="name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, DATE(creation) as created_on, status, last_remark",
		order_by="creation DESC",
		base_conds=("DATE(creation) BETWEEN %s AND %s", "docstatus < 2"),
		date_mode="range",
		exec_scope="lead",
	),
	"leads_lost": SimpleDrilldownSpec(
		doctype="Hbs Crm Lead",
		table="`tabHbs Crm Lead`",
		columns=["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Lost Date", "Status", "Last Remark"],
		select_sql="name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, DATE(COALESCE(modified, creation)) as lost_date, status, last_remark",
		order_by="modified DESC",
		base_conds=("LOWER(status) = 'lost'", "DATE(COALESCE(modified, creation)) BETWEEN %s AND %s", "docstatus < 2"),
		date_mode="range",
		exec_scope="lead",
	),
	"leads_visits": SimpleDrilldownSpec(
		doctype="Hbs Crm Lead",
		table="`tabHbs Crm Lead`",
		columns=["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Follow-up Date", "Status", "Last Remark"],
		select_sql="name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, follow_up_date, status, last_remark",
		order_by="modified DESC",
		base_conds=("demo_done = 1", "docstatus < 2"),
		exec_scope="lead",
	),
	"tss_pending": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Expiry Date", "Follow-up Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, follow_up_date, crm_status as status, last_remark",
		order_by="COALESCE(acc_expiry_date, portal_expiry_date) ASC",
		base_conds=("COALESCE(LOWER(crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new')", "COALESCE(acc_expiry_date, portal_expiry_date) BETWEEN %s AND %s", "COALESCE(isdeleted, 0) = 0"),
		date_mode="range",
		exec_scope="tss",
	),
	"tss_overdue": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Follow-up Date", "Overdue Days", "Expiry Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, follow_up_date, DATEDIFF(CURDATE(), DATE_ADD(follow_up_date, INTERVAL 10 DAY)) as overdue_days, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, crm_status as status, last_remark",
		order_by="follow_up_date ASC",
		base_conds=("DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE()", "crm_status NOT IN ('Won', 'Renewed', 'Closed', 'Lost', 'Sold', 'Closed - Won', 'Closed - Lost')", "COALESCE(isdeleted, 0) = 0"),
		exec_scope="tss",
	),
	"tss_won": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Expiry Date", "Renewed On", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(previous_tss_expiry_date, acc_expiry_date) as expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, crm_status as status, last_remark",
		order_by="COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC",
		base_conds=(
			"LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')",
			"COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) BETWEEN %s AND %s",
			"((previous_tss_expiry_date IS NOT NULL AND previous_tss_expiry_date BETWEEN %s AND %s) OR (previous_tss_expiry_date IS NULL AND (acc_expiry_date BETWEEN %s AND %s OR acc_expiry_date > %s)))",
			"COALESCE(isdeleted, 0) = 0",
		),
		date_mode="tss_won",
		exec_scope="tss",
		count_total=True,
	),
	"tss_old_renewal": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Old Expiry Date", "Renewed On", "New Expiry Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(previous_tss_expiry_date, acc_expiry_date) as old_expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, acc_expiry_date as new_expiry_date, crm_status as status, last_remark",
		order_by="COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC",
		base_conds=("LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')", "COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) BETWEEN %s AND %s", "COALESCE(previous_tss_expiry_date, acc_expiry_date) < %s", "COALESCE(isdeleted, 0) = 0"),
		date_mode="old",
		exec_scope="tss",
		count_total=True,
	),
	"tss_lost": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Expiry Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, crm_status as status, last_remark",
		order_by="modified DESC",
		base_conds=("LOWER(crm_status) IN ('lost', 'not interested', 'closed - lost')", "COALESCE(acc_expiry_date, portal_expiry_date) BETWEEN %s AND %s", "COALESCE(isdeleted, 0) = 0"),
		date_mode="range",
		exec_scope="tss",
	),
	"transferred_tss_all": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Expiry Date", "Follow-up Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, follow_up_date, crm_status as status, last_remark",
		order_by="data_transfer_date DESC, name ASC",
		base_conds=("data_transfer_date BETWEEN %s AND %s", "COALESCE(isdeleted, 0) = 0"),
		date_mode="range",
		exec_scope="tss",
	),
	"transferred_tss_pending": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Follow-up Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, follow_up_date, crm_status as status, last_remark",
		order_by="follow_up_date ASC, data_transfer_date DESC",
		base_conds=("data_transfer_date BETWEEN %s AND %s", "COALESCE(LOWER(crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new')", "COALESCE(isdeleted, 0) = 0"),
		date_mode="range",
		exec_scope="tss",
	),
	"transferred_tss_overdue": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Follow-up Date", "Overdue Days", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, follow_up_date, DATEDIFF(CURDATE(), DATE_ADD(follow_up_date, INTERVAL 10 DAY)) as overdue_days, crm_status as status, last_remark",
		order_by="follow_up_date ASC",
		base_conds=("data_transfer_date BETWEEN %s AND %s", "DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE()", "crm_status NOT IN ('Won', 'Renewed', 'Closed', 'Lost', 'Sold', 'Closed - Won', 'Closed - Lost')", "COALESCE(isdeleted, 0) = 0"),
		date_mode="range",
		exec_scope="tss",
	),
	"transferred_tss_won": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Expiry Date", "Renewed On", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(previous_tss_expiry_date, acc_expiry_date) as expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, crm_status as status, last_remark",
		order_by="COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC",
		base_conds=("data_transfer_date BETWEEN %s AND %s", "LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')", "COALESCE(previous_tss_expiry_date, acc_expiry_date) >= %s", "COALESCE(isdeleted, 0) = 0"),
		date_mode="old",
		exec_scope="tss",
		count_total=True,
	),
	"transferred_tss_old_renewal": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Old Expiry Date", "Renewed On", "New Expiry Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(previous_tss_expiry_date, acc_expiry_date) as old_expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, acc_expiry_date as new_expiry_date, crm_status as status, last_remark",
		order_by="COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC",
		base_conds=("data_transfer_date BETWEEN %s AND %s", "LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')", "COALESCE(previous_tss_expiry_date, acc_expiry_date) < %s", "COALESCE(isdeleted, 0) = 0"),
		date_mode="old",
		exec_scope="tss",
		count_total=True,
	),
	"transferred_tss_lost": SimpleDrilldownSpec(
		doctype="Hbs Tally Renewal",
		table="`tabHbs Tally Renewal`",
		columns=["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Expiry Date", "Status", "Last Remark"],
		select_sql="name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, crm_status as status, last_remark",
		order_by="modified DESC",
		base_conds=("data_transfer_date BETWEEN %s AND %s", "LOWER(crm_status) IN ('lost', 'not interested', 'closed - lost')", "COALESCE(isdeleted, 0) = 0"),
		date_mode="range",
		exec_scope="tss",
	),
	"outstanding_all": SimpleDrilldownSpec(
		doctype="Hbs Outstanding",
		table="`tabHbs Outstanding`",
		columns=["Bill No", "Party Name", "Contact Person", "Phone", "Bill Date", "Due Date", "Pending Amt", "Overdue Days", "Executive", "Payment Status", "Status", "Last Remark"],
		select_sql="bill_no, party_name, contact_person, contact_number as phone, bill_date, due_date, pending_amt, overdue_days, executive_1 as executive, payment_status, status, last_remark",
		order_by="pending_amt DESC",
		base_conds=("pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'"),
		exec_scope="out",
	),
	"outstanding_15": SimpleDrilldownSpec(
		doctype="Hbs Outstanding",
		table="`tabHbs Outstanding`",
		columns=["Bill No", "Party Name", "Contact Person", "Phone", "Bill Date", "Due Date", "Pending Amt", "Overdue Days", "Executive", "Payment Status", "Status", "Last Remark"],
		select_sql="bill_no, party_name, contact_person, contact_number as phone, bill_date, due_date, pending_amt, overdue_days, executive_1 as executive, payment_status, status, last_remark",
		order_by="pending_amt DESC",
		base_conds=("pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'", "DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 15"),
		exec_scope="out",
	),
	"outstanding_30": SimpleDrilldownSpec(
		doctype="Hbs Outstanding",
		table="`tabHbs Outstanding`",
		columns=["Bill No", "Party Name", "Contact Person", "Phone", "Bill Date", "Due Date", "Pending Amt", "Overdue Days", "Executive", "Payment Status", "Status", "Last Remark"],
		select_sql="bill_no, party_name, contact_person, contact_number as phone, bill_date, due_date, pending_amt, overdue_days, executive_1 as executive, payment_status, status, last_remark",
		order_by="pending_amt DESC",
		base_conds=("pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'", "DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 30"),
		exec_scope="out",
	),
	"outstanding_parties": SimpleDrilldownSpec(
		doctype="Hbs Outstanding",
		table="`tabHbs Outstanding`",
		columns=["Party Name", "Contact Person", "Phone", "Total Balance", "Executive", "Status", "Last Remark"],
		select_sql="party_name, contact_person, contact_number as phone, SUM(pending_amt) as total_balance, executive_1 as executive, status, MAX(last_remark) as last_remark",
		order_by="total_balance DESC",
		base_conds=("pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'"),
		exec_scope="out",
		group_by="party_name, contact_person, contact_number, executive_1, status",
	),
}


def _date_params(date_mode: str, from_dt, to_dt) -> list:
	if date_mode == "range":
		return [from_dt, to_dt]
	if date_mode == "old":
		return [from_dt, to_dt, from_dt]
	if date_mode == "tss_won":
		return [from_dt, to_dt, from_dt, to_dt, from_dt, to_dt, to_dt]
	return []


def _apply_exec_scope(conds: list[str], params: list, exec_scope: str, target_execs, exec_aliases):
	if not target_execs:
		return
	tup = tuple(exec_aliases)
	if exec_scope == "lead":
		conds.append(LEAD_EXEC_FILTER)
		params.extend([tup, tup, tup])
	elif exec_scope == "tss":
		conds.append(TSS_EXEC_FILTER)
		params.extend([tup, tup])
	elif exec_scope == "out":
		conds.append(OUT_EXEC_FILTER)
		params.extend([tup, tup])


def _run_sales_drilldown(metric_type, target_execs, exec_aliases, from_dt, to_dt, limit, offset, can_inc: bool):
	conds = ["voucher_date BETWEEN %s AND %s", "docstatus < 2"]
	params = [from_dt, to_dt]
	if metric_type in ("sales_all", "sales_billing"):
		conds.append("voucher_type != 'Credit Note'")
	elif metric_type == "sales_credit":
		conds.append("voucher_type = 'Credit Note'")
	elif metric_type == "sales_incentive":
		conds.append("COALESCE(incentive, 0) > 0")

	if target_execs:
		conds.append("(executive IN %s OR executive_name IN %s)")
		params.extend([tuple(exec_aliases), tuple(exec_aliases)])

	where = " AND ".join(conds)
	columns = ["ID", "Voucher Date", "Vch No", "Voucher Type", "Party Name", "Item Name", "Qty", "Rate", "Amount", "Executive", "Incentive"]

	if not target_execs:
		tot_res = frappe.db.sql(
			f"""
			SELECT COUNT(1) as total_count,
				COALESCE(SUM(CASE WHEN voucher_type != 'Credit Note' THEN line_amt ELSE -line_amt END), 0) as net_amt,
				COALESCE(SUM(line_amt), 0) as total_amt,
				COALESCE(SUM(inc), 0) as total_inc
			FROM (
				SELECT vch_no, voucher_type, item_name, COALESCE(NULLIF(master_id, ''), name),
					MAX(actual_amt) as line_amt, SUM(incentive) as inc
				FROM `tabHbs Incentive Sheet` WHERE {where}
				GROUP BY vch_no, voucher_type, item_name, COALESCE(NULLIF(master_id, ''), name)
			) distinct_lines
			""",
			tuple(params),
			as_dict=True,
		)
		rows = frappe.db.sql(
			f"""
			SELECT MIN(name) as name, voucher_date, vch_no, voucher_type, party_name, item_name,
				MAX(qty) as qty, MAX(rate) as rate, MAX(actual_amt) as amount,
				GROUP_CONCAT(DISTINCT COALESCE(NULLIF(executive_name, ''), executive) SEPARATOR ', ') as executive,
				SUM(incentive) as incentive
			FROM `tabHbs Incentive Sheet` WHERE {where}
			GROUP BY vch_no, voucher_type, item_name, COALESCE(NULLIF(master_id, ''), name)
			ORDER BY voucher_date DESC LIMIT %s OFFSET %s
			""",
			tuple(params + [cint(limit), offset]),
			as_dict=True,
		)
	else:
		tot_res = frappe.db.sql(
			f"""
			SELECT COUNT(1) as total_count,
				COALESCE(SUM(CASE WHEN voucher_type != 'Credit Note' THEN actual_amt ELSE -actual_amt END), 0) as net_amt,
				COALESCE(SUM(actual_amt), 0) as total_amt,
				COALESCE(SUM(incentive), 0) as total_inc
			FROM `tabHbs Incentive Sheet` WHERE {where}
			""",
			tuple(params),
			as_dict=True,
		)
		rows = frappe.db.sql(
			f"""
			SELECT name, voucher_date, vch_no, voucher_type, party_name, item_name, qty, rate,
				actual_amt as amount, executive_name as executive, incentive
			FROM `tabHbs Incentive Sheet` WHERE {where} ORDER BY voucher_date DESC LIMIT %s OFFSET %s
			""",
			tuple(params + [cint(limit), offset]),
			as_dict=True,
		)

	total_count = tot_res[0].total_count or 0 if tot_res else len(rows)
	if tot_res:
		if metric_type == "sales_net":
			total_amount = tot_res[0].net_amt or 0.0
		elif metric_type == "sales_incentive":
			total_amount = tot_res[0].total_inc or 0.0
		else:
			total_amount = tot_res[0].total_amt or 0.0
	else:
		total_amount = 0.0

	if not can_inc:
		if "Incentive" in columns:
			columns.remove("Incentive")
		for r in rows:
			r.pop("incentive", None)

	return "Hbs Incentive Sheet", columns, rows, {}, total_count, total_amount


def _run_ticket_drilldown(metric_type, target_execs, exec_aliases, from_dt, to_dt, limit, offset):
	conds = ["docstatus < 2"]
	params = []
	if metric_type == "ticket_created":
		conds.append("DATE(creation) BETWEEN %s AND %s")
		params.extend([from_dt, to_dt])
	elif metric_type == "ticket_pending":
		conds.append("UPPER(COALESCE(status, '')) IN ('NEW', 'FOLLOWUP', 'PENDING', 'OPEN', '')")
	elif metric_type == "ticket_resolved":
		conds.append("UPPER(COALESCE(status, '')) = 'COMPLETED'")
		conds.append("DATE(COALESCE(completed_on, modified, creation)) BETWEEN %s AND %s")
		params.extend([from_dt, to_dt])
	elif metric_type == "ticket_amc":
		conds.append("amc_status = 'YES'")
		conds.append("DATE(creation) BETWEEN %s AND %s")
		params.extend([from_dt, to_dt])
	elif metric_type == "ticket_overdue":
		conds.append("followup_date < CURDATE()")
		conds.append("UPPER(COALESCE(status, '')) NOT IN ('COMPLETED', 'LOST', 'CLOSED', 'CANCELLED')")

	if target_execs:
		tup = tuple(exec_aliases)
		if metric_type in ("ticket_created", "ticket_amc"):
			conds.append("executive IN %s")
			params.append(tup)
		elif metric_type in ("ticket_resolved", "ticket_pending", "ticket_overdue"):
			conds.append("COALESCE(NULLIF(executive2, ''), executive) IN %s")
			params.append(tup)
		else:
			conds.append("(executive IN %s OR executive2 IN %s)")
			params.extend([tup, tup])

	where = " AND ".join(conds)
	columns = ["Ticket ID", "Party Name", "Serial No", "Mobile", "Call Type", "AMC", "Priority", "Executive", "Follow-up Date", "Status", "Time Taken"]
	exec_col = "COALESCE(NULLIF(executive, ''), executive2)" if metric_type in ("ticket_created", "ticket_amc") else "COALESCE(NULLIF(executive2, ''), executive)"
	rows = frappe.db.sql(
		f"""
		SELECT name, party_name, serial_no, contact_phone as mobile, call_type,
			amc_status, priority, {exec_col} as executive, followup_date, status,
			COALESCE(NULLIF(total_time_taken, ''), pending_time) as time_taken
		FROM `tabsupport_ticket` WHERE {where} ORDER BY modified DESC LIMIT %s OFFSET %s
		""",
		tuple(params + [cint(limit), offset]),
		as_dict=True,
	)
	return "support_ticket", columns, rows, {}, None, None


def execute_drilldown(metric_type, target_execs, exec_aliases, from_dt, to_dt, page, limit, can_inc: bool):
	"""Execute the matching drill-down strategy and return normalized payload."""
	offset = (cint(page) - 1) * cint(limit)
	doctype, columns, rows, filters_list, total_count, total_amount = "", [], [], {}, None, None

	if metric_type in ("sales_all", "sales_billing", "sales_credit", "sales_net", "sales_incentive"):
		doctype, columns, rows, filters_list, total_count, total_amount = _run_sales_drilldown(
			metric_type, target_execs, exec_aliases, from_dt, to_dt, limit, offset, can_inc
		)
	elif metric_type in ("ticket_created", "ticket_pending", "ticket_resolved", "ticket_amc", "ticket_overdue", "ticket_all"):
		doctype, columns, rows, filters_list, total_count, total_amount = _run_ticket_drilldown(
			metric_type, target_execs, exec_aliases, from_dt, to_dt, limit, offset
		)
	elif metric_type in SIMPLE_STRATEGIES:
		spec = SIMPLE_STRATEGIES[metric_type]
		doctype = spec.doctype
		filters_list = dict(spec.default_filters or {})
		columns = list(spec.columns)
		conds = list(spec.base_conds)
		params = _date_params(spec.date_mode, from_dt, to_dt)
		_apply_exec_scope(conds, params, spec.exec_scope, target_execs, exec_aliases)
		where = " AND ".join(conds)
		group_sql = f" GROUP BY {spec.group_by}" if spec.group_by else ""
		if spec.count_total:
			total_count = frappe.db.sql(f"SELECT COUNT(1) FROM {spec.table} WHERE {where}", tuple(params))[0][0]
		rows = frappe.db.sql(
			f"SELECT {spec.select_sql} FROM {spec.table} WHERE {where}{group_sql} ORDER BY {spec.order_by} LIMIT %s OFFSET %s",
			tuple(params + [cint(limit), offset]),
			as_dict=True,
		)

	if total_count is None:
		total_count = len(rows)
	if total_amount is None:
		total_amount = sum(
			flt(r.get("pending_amt") or r.get("total_balance") or r.get("amount") or r.get("deal_value") or 0)
			for r in rows
		)

	return {
		"doctype": doctype,
		"columns": columns,
		"rows": rows,
		"filters": filters_list,
		"metric_type": metric_type,
		"total_count": total_count,
		"total_amount": total_amount,
	}
