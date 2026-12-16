"""ERPNext-backed Billing prefill, Draft Sales Invoice creation, commission lock, and GET API."""

import json
import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import cstr, flt, today
from hbs_crm.hbs_crm.api import _safe_date
from hbs_crm.hbs_crm.services.access_policy import is_owner_or_admin

GST_STATE_CODES = {
	"01": "Jammu and Kashmir",
	"02": "Himachal Pradesh",
	"03": "Punjab",
	"04": "Chandigarh",
	"05": "Uttarakhand",
	"06": "Haryana",
	"07": "Delhi",
	"08": "Rajasthan",
	"09": "Uttar Pradesh",
	"10": "Bihar",
	"11": "Sikkim",
	"12": "Arunachal Pradesh",
	"13": "Nagaland",
	"14": "Manipur",
	"15": "Mizoram",
	"16": "Tripura",
	"17": "Meghalaya",
	"18": "Assam",
	"19": "West Bengal",
	"20": "Jharkhand",
	"21": "Odisha",
	"22": "Chhattisgarh",
	"23": "Madhya Pradesh",
	"24": "Gujarat",
	"26": "Dadra and Nagar Haveli and Daman and Diu",
	"27": "Maharashtra",
	"29": "Karnataka",
	"30": "Goa",
	"31": "Lakshadweep",
	"32": "Kerala",
	"33": "Tamil Nadu",
	"34": "Puducherry",
	"35": "Andaman and Nicobar Islands",
	"36": "Telangana",
	"37": "Andhra Pradesh",
	"38": "Ladakh",
	"97": "Other Territory",
}

INDIAN_STATES_OPTIONS = "\n" + "\n".join(sorted(set(GST_STATE_CODES.values()) - {"Other Territory"}) + ["Other Territory"])


def state_from_gstin(gstin):
	code = cstr(gstin or "").strip()[:2]
	return GST_STATE_CODES.get(code, "")


def ensure_erpnext_billing_fields():
	"""Create idempotent Custom Fields on ERPNext Customer and Sales Invoice."""
	create_custom_fields(
		{
			"Customer": [
				{
					"fieldname": "hbs_tally_serial",
					"fieldtype": "Data",
					"label": "Tally Serial No",
					"insert_after": "customer_name",
					"unique": 1,
				},
				{
					"fieldname": "hbs_no_of_users",
					"fieldtype": "Int",
					"label": "No of Users",
					"insert_after": "hbs_tally_serial",
				},
				{
					"fieldname": "hbs_master_id",
					"fieldtype": "Data",
					"label": "Master ID",
					"insert_after": "hbs_no_of_users",
					"unique": 1,
				},
			],
			"Address": [
				{
					"fieldname": "hbs_gstin",
					"fieldtype": "Data",
					"label": "GSTIN",
					"insert_after": "pincode",
				},
			],
			"Sales Invoice": [
				{
					"fieldname": "hbs_tally_section",
					"fieldtype": "Section Break",
					"label": "HBS Tally Billing",
					"insert_after": "items",
					"collapsible": 0,
				},
				{
					"fieldname": "hbs_tally_renewal",
					"fieldtype": "Link",
					"label": "Tally Renewal",
					"options": "Hbs Tally Renewal",
					"insert_after": "hbs_tally_section",
				},
				{
					"fieldname": "hbs_tally_serial",
					"fieldtype": "Data",
					"label": "Tally Serial No",
					"insert_after": "hbs_tally_renewal",
				},
				{
					"fieldname": "hbs_billing_item",
					"fieldtype": "Link",
					"label": "Billing Item",
					"options": "Hbs Billing Item",
					"insert_after": "hbs_tally_serial",
				},
				{
					"fieldname": "hbs_edition",
					"fieldtype": "Select",
					"label": "Edition",
					"options": "\nGold\nSilver\nAuditor",
					"insert_after": "hbs_billing_item",
				},
				{
					"fieldname": "hbs_duration",
					"fieldtype": "Select",
					"label": "1 Year / 2 Year",
					"options": "\n1 Year\n2 Year",
					"insert_after": "hbs_edition",
				},
				{
					"fieldname": "hbs_pricing_type",
					"fieldtype": "Select",
					"label": "MRP / Non MRP",
					"options": "\nMRP\nNon MRP",
					"insert_after": "hbs_duration",
				},
				{
					"fieldname": "hbs_no_of_users",
					"fieldtype": "Int",
					"label": "No of Users",
					"insert_after": "hbs_pricing_type",
				},
				{
					"fieldname": "hbs_tally_col_break",
					"fieldtype": "Column Break",
					"insert_after": "hbs_no_of_users",
				},
				{
					"fieldname": "hbs_executive_1",
					"fieldtype": "Link",
					"label": "Executive 1",
					"options": "User",
					"insert_after": "hbs_tally_col_break",
				},
				{
					"fieldname": "hbs_executive_2",
					"fieldtype": "Link",
					"label": "Executive 2",
					"options": "User",
					"insert_after": "hbs_executive_1",
				},
				{
					"fieldname": "hbs_has_commission",
					"fieldtype": "Check",
					"label": "Commission Applicable",
					"insert_after": "hbs_executive_2",
				},
				{
					"fieldname": "hbs_commission_amount",
					"fieldtype": "Currency",
					"label": "Commission Amount",
					"depends_on": "eval:doc.hbs_has_commission",
					"insert_after": "hbs_has_commission",
				},
			],
		},
		update=True,
	)


def is_billing_approver(user=None) -> bool:
	resolved = user or (frappe.session.user if frappe.session else "Administrator")
	if is_owner_or_admin(resolved):
		return True
	return bool(
		frappe.db.exists(
			"Hbs Billing Approver",
			{"parent": "Hbs CRM Settings", "parenttype": "Hbs CRM Settings", "user": resolved},
		)
	)


@frappe.whitelist()
def can_edit_commission() -> bool:
	return bool(is_billing_approver())


@frappe.whitelist()
def can_edit_renewal_customer() -> bool:
	return bool(is_owner_or_admin())


def validate_sales_invoice_billing(doc, method=None):
	"""Enforce HBS Tally Billing validation and commission lock on ERPNext Sales Invoice."""
	if doc.get("hbs_billing_item") and not doc.get("hbs_edition"):
		doc.hbs_edition = frappe.db.get_value("Hbs Billing Item", doc.hbs_billing_item, "edition")

	if not doc.is_new() and not is_billing_approver():
		prev = frappe.db.get_value(
			"Sales Invoice",
			doc.name,
			["hbs_has_commission", "hbs_commission_amount"],
			as_dict=True,
		)
		if prev and prev.hbs_has_commission:
			if bool(doc.get("hbs_has_commission")) != bool(prev.hbs_has_commission) or flt(doc.get("hbs_commission_amount")) != flt(prev.hbs_commission_amount):
				frappe.throw(
					_("Only Billing Approvers, Owner, or Admin can modify Commission once it is enabled."),
					frappe.PermissionError,
				)

	if doc.get("hbs_has_commission"):
		if flt(doc.get("hbs_commission_amount")) <= 0:
			frappe.throw(_("Please enter a valid Commission Amount."))
	elif doc.meta.has_field("hbs_commission_amount"):
		doc.hbs_commission_amount = 0.0


def before_submit_sales_invoice(doc, method=None):
	"""Restrict submitting HBS Tally Sales Invoices to Billing Approvers or Owner/Admin."""
	if doc.get("hbs_tally_renewal") or doc.get("hbs_billing_item") or doc.get("hbs_tally_serial"):
		if not is_billing_approver():
			frappe.throw(
				_("Only authorized Billing Approvers or Owner/Admin can submit billing invoices."),
				frappe.PermissionError,
			)


def _get_default_company():
	return (
		frappe.defaults.get_user_default("Company")
		or frappe.db.get_single_value("Global Defaults", "default_company")
		or frappe.db.get_value("Company", {}, "name")
		or ""
	)


def _get_company_state(company):
	if company:
		addr_names = frappe.get_all(
			"Dynamic Link",
			filters={"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
			pluck="parent",
		)
		if addr_names:
			state = frappe.db.get_value("Address", {"name": ["in", addr_names]}, "state")
			if state:
				return cstr(state).strip()
	comp_state = cstr(frappe.db.get_single_value("Hbs CRM Settings", "company_state") or "").strip()
	if not comp_state:
		comp_gstin = cstr(frappe.db.get_single_value("Hbs CRM Settings", "company_gstin") or "").strip()
		comp_state = state_from_gstin(comp_gstin)
	return comp_state


def compute_gst_split(amount, company_state, party_state):
	total_gst = round(flt(amount) * 0.18, 2)
	comp = cstr(company_state or "").strip().lower()
	party = cstr(party_state or "").strip().lower()
	if comp and party and comp == party:
		cgst = round(total_gst / 2, 2)
		sgst = round(total_gst - cgst, 2)
		return {"gst_type": "CGST + SGST", "cgst_amount": cgst, "sgst_amount": sgst, "igst_amount": 0.0, "gst_amount": total_gst}
	return {"gst_type": "IGST", "cgst_amount": 0.0, "sgst_amount": 0.0, "igst_amount": total_gst, "gst_amount": total_gst}


def _get_customer_addresses(customer_name):
	if not customer_name:
		return []
	addr_names = frappe.get_all(
		"Dynamic Link",
		filters={"link_doctype": "Customer", "link_name": customer_name, "parenttype": "Address"},
		pluck="parent",
	)
	if not addr_names:
		return []
	rows = frappe.get_all(
		"Address",
		filters={"name": ["in", addr_names], "disabled": 0},
		fields=["name", "address_title", "address_line1", "address_line2", "city", "state", "pincode", "hbs_gstin", "is_primary_address", "phone", "email_id"],
		order_by="is_primary_address desc, creation asc",
	)
	out = []
	for r in rows:
		parts = [p for p in (r.address_line1, r.address_line2, r.city, r.state, r.pincode) if cstr(p).strip()]
		out.append({
			"name": r.name,
			"address_title": r.address_title or r.name,
			"address": ", ".join(parts),
			"state": cstr(r.state or "").strip(),
			"gstin": cstr(r.get("hbs_gstin") or "").strip().upper(),
			"is_default": 1 if r.is_primary_address else 0,
			"phone": r.phone or "",
			"email_id": r.email_id or "",
		})
	return out


def _get_customer_contacts(customer_name):
	if not customer_name:
		return []
	contact_names = frappe.get_all(
		"Dynamic Link",
		filters={"link_doctype": "Customer", "link_name": customer_name, "parenttype": "Contact"},
		pluck="parent",
	)
	if not contact_names:
		return []
	rows = frappe.get_all(
		"Contact",
		filters={"name": ["in", contact_names]},
		fields=["name", "first_name", "last_name", "full_name", "mobile_no", "phone", "email_id", "is_primary_contact"],
		order_by="is_primary_contact desc, creation desc",
	)
	out = []
	for r in rows:
		person = cstr(r.full_name or " ".join(p for p in (r.first_name, r.last_name) if p) or r.name).strip()
		mobile = cstr(r.mobile_no or r.phone or "").strip()
		email = cstr(r.email_id or "").strip()
		label_parts = [p for p in (person, mobile, email) if p]
		out.append({
			"name": r.name,
			"label": " | ".join(label_parts) if label_parts else r.name,
			"contact_person": person,
			"mobile": mobile,
			"email": email,
			"is_primary": 1 if r.is_primary_contact else 0,
		})
	return out


@frappe.whitelist(methods=["GET"])
def get_billing_prefill(renewal_name):
	"""Return prefill payload from ERPNext Customer + Address (by hbs_tally_serial) with Hbs Tally Renewal fallback."""
	renewal = frappe.get_doc("Hbs Tally Renewal", renewal_name)
	renewal.check_permission("read")
	if not frappe.has_permission("Sales Invoice", "create"):
		frappe.throw(_("You are not authorized to create a Sales Invoice."), frappe.PermissionError)

	serial = cstr(renewal.tss_tally_serial or renewal.tally_serial or "").strip()
	customer_doc = None
	cust_name = cstr(renewal.get("customer") or "").strip()
	if cust_name and frappe.db.exists("Customer", cust_name):
		customer_doc = frappe.get_doc("Customer", cust_name)
	elif serial:
		cust_name = frappe.db.get_value("Customer", {"hbs_tally_serial": serial}, "name")
		if cust_name:
			customer_doc = frappe.get_doc("Customer", cust_name)

	client_addresses = _get_customer_addresses(customer_doc.name if customer_doc else None)
	default_addr = next((a for a in client_addresses if a["is_default"]), client_addresses[0] if client_addresses else None)
	client_contacts = _get_customer_contacts(customer_doc.name if customer_doc else None)
	default_contact = next((c for c in client_contacts if c["is_primary"]), client_contacts[0] if client_contacts else None)

	first_item = (renewal.get("items") or [None])[0]
	qty = flt(first_item.qty) if first_item and flt(first_item.qty) > 0 else 1
	rate = flt(first_item.rate or 0) if first_item else 0.0
	amount = round(qty * rate, 2)

	gst_no = cstr((default_addr["gstin"] if default_addr and default_addr.get("gstin") else None) or (customer_doc.tax_id if customer_doc else None) or renewal.gstin or "").strip().upper()
	party_state = (default_addr["state"] if default_addr and default_addr["state"] else None) or state_from_gstin(gst_no)
	company = _get_default_company()
	company_state = _get_company_state(company)
	gst_split = compute_gst_split(amount, company_state, party_state)

	item_code = cstr(first_item.item_name or "").strip() if first_item else ""
	item_title = (frappe.db.get_value("Hbs Product", item_code, "item_name") or item_code) if item_code else ""

	return {
		"tally_renewal": renewal.name,
		"customer": customer_doc.name if customer_doc else None,
		"company": company,
		"billing_date": today(),
		"serial_no": (customer_doc.get("hbs_tally_serial") if customer_doc else None) or serial,
		"party_name": (customer_doc.customer_name if customer_doc else None) or cstr(renewal.cc_acc_name or renewal.portal_acc_name or "").strip(),
		"address": (default_addr["address"] if default_addr else None) or cstr(renewal.address or renewal.portal_address or "").strip(),
		"customer_address": default_addr["name"] if default_addr else "",
		"client_addresses": client_addresses,
		"default_address_title": default_addr["address_title"] if default_addr else "",
		"gst_no": gst_no,
		"party_state": party_state,
		"company_state": company_state,
		"state_options": INDIAN_STATES_OPTIONS,
		"gst_type": gst_split["gst_type"],
		"cgst_amount": gst_split["cgst_amount"],
		"sgst_amount": gst_split["sgst_amount"],
		"igst_amount": gst_split["igst_amount"],
		"email": (default_contact["email"] if default_contact else None) or (customer_doc.email_id if customer_doc else None) or (default_addr["email_id"] if default_addr else None) or cstr(renewal.cc_email or renewal.portal_email or "").strip(),
		"mobile": (default_contact["mobile"] if default_contact else None) or (customer_doc.mobile_no if customer_doc else None) or (default_addr["phone"] if default_addr else None) or cstr(renewal.cc_mobile or renewal.portal_mobile or "").strip(),
		"contact_person": (default_contact["contact_person"] if default_contact else None) or cstr(renewal.cc_contact or renewal.portal_contact or "").strip(),
		"customer_contact": default_contact["name"] if default_contact else "",
		"client_contacts": client_contacts,
		"default_contact_label": default_contact["label"] if default_contact else "",
		"no_of_users": (customer_doc.get("hbs_no_of_users") if customer_doc else None) or 0,
		"executive_1": renewal.crm_ex_1 or "",
		"executive_2": "",
		"item_name": item_code,
		"item_title": item_title,
		"description": cstr(first_item.description or "").strip() if first_item else "",
		"qty": qty,
		"rate": rate,
		"amount": amount,
		"duration": "1 Year",
		"pricing_type": "MRP",
	}


def _get_customer_defaults():
	cust_group = frappe.db.get_single_value("Selling Settings", "customer_group") or frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
	territory = frappe.db.get_single_value("Selling Settings", "territory") or frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
	return cust_group, territory


def _resolve_or_create_customer(payload):
	serial = cstr(payload.get("serial_no") or "").strip()
	cust_name = payload.get("customer")
	if not cust_name and serial:
		cust_name = frappe.db.get_value("Customer", {"hbs_tally_serial": serial}, "name")
	if cust_name and frappe.db.exists("Customer", cust_name):
		return cust_name

	party_name = cstr(payload.get("party_name") or serial or "Walk-in Customer").strip()
	cust_group, territory = _get_customer_defaults()
	cust = frappe.get_doc({
		"doctype": "Customer",
		"customer_name": party_name,
		"customer_type": "Company",
		"customer_group": cust_group,
		"territory": territory,
		"tax_id": cstr(payload.get("gst_no") or "").strip().upper() or None,
		"mobile_no": cstr(payload.get("mobile") or "").strip() or None,
		"email_id": cstr(payload.get("email") or "").strip() or None,
		"hbs_tally_serial": serial or None,
		"hbs_no_of_users": payload.get("no_of_users") or 0,
	})
	cust.insert()
	return cust.name


def _resolve_or_create_customer_address(customer_name, payload):
	if payload.get("customer_address") and frappe.db.exists("Address", payload.get("customer_address")):
		return payload.get("customer_address")
	addr_text = cstr(payload.get("address") or "").strip()
	party_state = cstr(payload.get("party_state") or "").strip()
	if not addr_text and not party_state:
		return None
	addr = frappe.get_doc({
		"doctype": "Address",
		"address_title": cstr(payload.get("party_name") or customer_name).strip(),
		"address_type": "Billing",
		"address_line1": addr_text or party_state,
		"city": party_state or "India",
		"state": party_state,
		"country": "India",
		"phone": cstr(payload.get("mobile") or "").strip(),
		"email_id": cstr(payload.get("email") or "").strip(),
		"hbs_gstin": cstr(payload.get("gst_no") or "").strip().upper(),
		"is_primary_address": 1,
		"links": [{"link_doctype": "Customer", "link_name": customer_name}],
	})
	addr.insert()
	return addr.name


def _resolve_or_create_customer_contact(customer_name, payload):
	if not payload.get("is_new_contact") and payload.get("customer_contact") and frappe.db.exists("Contact", payload.get("customer_contact")):
		return payload.get("customer_contact")

	person = cstr(payload.get("contact_person") or "").strip()
	mobile = cstr(payload.get("mobile") or "").strip()
	email = cstr(payload.get("email") or "").strip()
	if not (person or mobile or email):
		return None

	existing_contacts = frappe.get_all(
		"Dynamic Link",
		filters={"link_doctype": "Customer", "link_name": customer_name, "parenttype": "Contact"},
		pluck="parent",
	)
	for cname in existing_contacts:
		frappe.db.set_value("Contact", cname, "is_primary_contact", 0)

	contact_doc = {
		"doctype": "Contact",
		"first_name": person or cstr(payload.get("party_name") or customer_name).strip(),
		"is_primary_contact": 1,
		"links": [{"link_doctype": "Customer", "link_name": customer_name}],
	}
	if email:
		contact_doc["email_ids"] = [{"email_id": email, "is_primary": 1}]
	if mobile:
		contact_doc["phone_nos"] = [{"phone": mobile, "is_primary_mobile_no": 1}]
	contact = frappe.get_doc(contact_doc)
	contact.insert()

	cust_updates = {"customer_primary_contact": contact.name}
	if mobile:
		cust_updates["mobile_no"] = mobile
	if email:
		cust_updates["email_id"] = email
	frappe.db.set_value("Customer", customer_name, cust_updates)
	return contact.name


def _resolve_or_create_erp_item(item_code_or_name):
	title = ""
	if item_code_or_name and frappe.db.exists("Hbs Product", item_code_or_name):
		title = frappe.db.get_value("Hbs Product", item_code_or_name, "item_name") or ""
	item_code = cstr(title or item_code_or_name or "Tally Service").strip()[:140]
	if frappe.db.exists("Item", item_code):
		return item_code
	item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	uom = frappe.db.get_value("UOM", "Nos", "name") or frappe.db.get_value("UOM", {}, "name") or "Nos"
	item = frappe.get_doc({
		"doctype": "Item",
		"item_code": item_code,
		"item_name": item_code,
		"item_group": item_group,
		"stock_uom": uom,
		"is_stock_item": 0,
	})
	item.insert(ignore_permissions=True)
	return item.name


def _apply_gst_template(si, company, is_intra):
	templates = frappe.get_all(
		"Sales Taxes and Charges Template",
		filters={"company": company, "disabled": 0},
		fields=["name", "title"],
	)
	if not templates:
		return
	keywords = ("cgst", "sgst", "in-state", "in state", "local") if is_intra else ("igst", "out-of-state", "out of state", "inter")
	chosen = next((t.name for t in templates if any(k in (t.title or t.name).lower() for k in keywords)), None)
	if chosen:
		si.taxes_and_charges = chosen
		tmpl = frappe.get_doc("Sales Taxes and Charges Template", chosen)
		for row in tmpl.taxes or []:
			si.append("taxes", {
				"charge_type": row.charge_type,
				"account_head": row.account_head,
				"description": row.description,
				"rate": row.rate,
			})


@frappe.whitelist(methods=["POST"])
def create_billing_request(data):
	"""Create a Draft ERPNext Sales Invoice from the Tally Renewal billing dialog."""
	if not frappe.has_permission("Sales Invoice", "create"):
		frappe.throw(_("You are not authorized to create a Sales Invoice."), frappe.PermissionError)

	payload = json.loads(data) if isinstance(data, str) else dict(data or {})
	if not cstr(payload.get("billing_item") or "").strip():
		frappe.throw(_("Billing Item is compulsory."), frappe.ValidationError)

	if not (
		cstr(payload.get("contact_person") or "").strip()
		and cstr(payload.get("mobile") or "").strip()
		and cstr(payload.get("email") or "").strip()
	):
		frappe.throw(_("Customer Name, Mobile, and Email are compulsory."), frappe.ValidationError)

	company = payload.get("company") or _get_default_company()
	if not company:
		frappe.throw(_("Please configure a default Company in ERPNext."))

	customer = _resolve_or_create_customer(payload)
	customer_address = _resolve_or_create_customer_address(customer, payload)
	customer_contact = _resolve_or_create_customer_contact(customer, payload)
	erp_item = _resolve_or_create_erp_item(payload.get("item_name"))

	company_state = _get_company_state(company)
	party_state = cstr(payload.get("party_state") or "").strip() or state_from_gstin(payload.get("gst_no"))
	is_intra = bool(company_state and party_state and company_state.lower() == party_state.lower())

	si = frappe.get_doc({
		"doctype": "Sales Invoice",
		"company": company,
		"customer": customer,
		"customer_address": customer_address,
		"contact_person": customer_contact,
		"posting_date": payload.get("billing_date") or today(),
		"set_posting_time": 1,
		"due_date": payload.get("billing_date") or today(),
		"items": [
			{
				"item_code": erp_item,
				"description": cstr(payload.get("description") or erp_item).strip(),
				"qty": flt(payload.get("qty") or 1),
				"rate": flt(payload.get("rate") or 0),
			}
		],
		"hbs_tally_renewal": payload.get("tally_renewal"),
		"hbs_tally_serial": cstr(payload.get("serial_no") or "").strip(),
		"hbs_billing_item": payload.get("billing_item") or None,
		"hbs_edition": payload.get("edition") or None,
		"hbs_duration": payload.get("duration") or "1 Year",
		"hbs_pricing_type": payload.get("pricing_type") or "MRP",
		"hbs_no_of_users": payload.get("no_of_users") or 0,
		"hbs_executive_1": payload.get("executive_1") or None,
		"hbs_executive_2": payload.get("executive_2") or None,
		"hbs_has_commission": 1 if payload.get("has_commission") else 0,
		"hbs_commission_amount": flt(payload.get("commission_amount") or 0),
	})
	_apply_gst_template(si, company, is_intra)
	si.insert()
	if payload.get("tally_renewal") and frappe.db.exists("Hbs Tally Renewal", payload.get("tally_renewal")):
		if not frappe.db.get_value("Hbs Tally Renewal", payload.get("tally_renewal"), "customer"):
			frappe.db.set_value("Hbs Tally Renewal", payload.get("tally_renewal"), "customer", customer)
	return {"status": "created", "name": si.name, "doctype": "Sales Invoice"}


@frappe.whitelist(methods=["GET"])
def get_billing_records(from_date=None, to_date=None):
	"""External GET API for Company Billing: returns Submitted Sales Invoices between from_date and to_date."""
	if not frappe.has_permission("Sales Invoice", "read"):
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	start = _safe_date(from_date or today())
	end = _safe_date(to_date or start)
	if not start or not end:
		frappe.throw(_("Invalid date format. Use YYYY-MM-DD or DD-MM-YYYY."))
	if start > end:
		frappe.throw(_("from_date cannot be after to_date."))

	records = frappe.get_all(
		"Sales Invoice",
		filters={
			"docstatus": 1,
			"posting_date": ["between", [start, end]],
			"hbs_tally_renewal": ["is", "set"],
		},
		fields=[
			"name",
			"company",
			"posting_date",
			"customer",
			"customer_name",
			"customer_address",
			"address_display",
			"contact_mobile",
			"contact_email",
			"tax_id",
			"net_total",
			"total_taxes_and_charges",
			"grand_total",
			"hbs_tally_renewal",
			"hbs_tally_serial",
			"hbs_billing_item",
			"hbs_edition",
			"hbs_duration",
			"hbs_pricing_type",
			"hbs_no_of_users",
			"hbs_executive_1",
			"hbs_executive_2",
			"hbs_has_commission",
			"hbs_commission_amount",
			"modified",
		],
		order_by="posting_date asc, creation asc",
	)

	inv_names = [r["name"] for r in records]
	addr_names = list({r["customer_address"] for r in records if r.get("customer_address")})
	exec_users = list({u for r in records for u in (r.get("hbs_executive_1"), r.get("hbs_executive_2")) if u})

	addr_info = {}
	if addr_names:
		for a in frappe.get_all(
			"Address",
			filters={"name": ["in", addr_names]},
			fields=["name", "address_line1", "address_line2", "city", "state", "pincode", "country", "phone", "email_id"],
		):
			parts = [p for p in (a.address_line1, a.address_line2, a.city, a.state, a.pincode) if cstr(p).strip()]
			addr_info[a.name] = {
				"address_line1": cstr(a.address_line1 or "").strip(),
				"address_line2": cstr(a.address_line2 or "").strip(),
				"city": cstr(a.city or "").strip(),
				"state": cstr(a.state or "").strip(),
				"pincode": cstr(a.pincode or "").strip(),
				"country": cstr(a.country or "India").strip(),
				"address": ", ".join(parts),
				"phone": cstr(a.phone or "").strip(),
				"email_id": cstr(a.email_id or "").strip(),
			}

	exec_names = {}
	if exec_users:
		for u in frappe.get_all("User", filters={"name": ["in", exec_users]}, fields=["name", "full_name"]):
			exec_names[u.name] = u.full_name or u.name

	items_by_inv = {}
	taxes_by_inv = {}
	if inv_names:
		for it in frappe.get_all(
			"Sales Invoice Item",
			filters={"parent": ["in", inv_names]},
			fields=["parent", "item_code", "item_name", "qty", "rate", "amount"],
			order_by="idx asc",
		):
			items_by_inv.setdefault(it.parent, []).append(it)
		for tx in frappe.get_all(
			"Sales Taxes and Charges",
			filters={"parent": ["in", inv_names]},
			fields=["parent", "account_head", "description", "rate", "tax_amount"],
		):
			taxes_by_inv.setdefault(tx.parent, []).append(tx)

	comp_state_cache = {}
	structured_records = []
	for r in records:
		comp = r.get("company")
		if comp not in comp_state_cache:
			comp_state_cache[comp] = _get_company_state(comp)
		company_state = comp_state_cache[comp]
		addr_entry = addr_info.get(r.get("customer_address"), {})
		party_state = addr_entry.get("state") or state_from_gstin(r.get("tax_id"))
		raw_lines = [
			addr_entry.get("address_line1"),
			addr_entry.get("address_line2"),
		]
		city_val = cstr(addr_entry.get("city") or "").strip()
		if city_val and city_val.lower() != cstr(party_state or "").strip().lower():
			raw_lines.append(city_val)
		if not any(raw_lines):
			fallback_addr = frappe.utils.strip_html(cstr(r.get("address_display") or "")).strip()
			raw_lines = fallback_addr.splitlines()
		state_norm = cstr(party_state or "").strip().lower()
		address_list = []
		for chunk in raw_lines:
			for sub in cstr(chunk or "").splitlines():
				clean = sub.strip()
				if clean and clean.lower() != state_norm:
					address_list.append({"address": clean})

		tx_rows = taxes_by_inv.get(r["name"], [])
		if tx_rows:
			gst_list = []
			for t in tx_rows:
				label = (t.account_head or t.description or "").lower()
				gtype = "CGST" if "cgst" in label else ("SGST" if "sgst" in label else ("IGST" if "igst" in label else (t.description or t.account_head or "TAX")))
				gst_list.append({
					"type": gtype,
					"account_head": t.account_head or "",
					"rate": flt(t.rate),
					"amount": round(flt(t.tax_amount), 2),
				})
			gst_type = "CGST + SGST" if any(g["type"] in ("CGST", "SGST") for g in gst_list) else ("IGST" if any(g["type"] == "IGST" for g in gst_list) else compute_gst_split(r.net_total, company_state, party_state)["gst_type"])
			gst_amount = round(flt(r.total_taxes_and_charges), 2)
			grand_total = round(flt(r.grand_total), 2)
		else:
			split = compute_gst_split(r.net_total, company_state, party_state)
			gst_type, gst_amount = split["gst_type"], split["gst_amount"]
			grand_total = round(flt(r.net_total) + gst_amount, 2)
			if gst_type == "CGST + SGST":
				gst_list = [
					{"type": "CGST", "rate": 9.0, "amount": split["cgst_amount"]},
					{"type": "SGST", "rate": 9.0, "amount": split["sgst_amount"]},
				]
			else:
				gst_list = [{"type": "IGST", "rate": 18.0, "amount": split["igst_amount"]}]

		serial_no = cstr(r.get("hbs_tally_serial") or "").strip()
		incentive_list = []
		if r.get("hbs_executive_1"):
			incentive_list.append({
				"executive": exec_names.get(r.get("hbs_executive_1")) or r.get("hbs_executive_1"),
				"roll_type": "Executive 1",
			})
		if r.get("hbs_executive_2"):
			incentive_list.append({
				"executive": exec_names.get(r.get("hbs_executive_2")) or r.get("hbs_executive_2"),
				"roll_type": "Executive 2",
			})

		items_list = []
		for it in items_by_inv.get(r["name"], []):
			qty = flt(it.qty)
			rate = flt(it.rate)
			amt = round(flt(it.amount), 2)
			items_list.append({
				"item_code": it.item_code,
				"item_name": it.item_name,
				"billing_item": r.get("hbs_billing_item") or "",
				"serial_no": serial_no,
				"qty": qty,
				"rate": rate,
				"amount": amt,
				"batch": [
					{
						"serial_no": serial_no,
						"qty": qty,
						"rate": rate,
						"amount": amt,
					}
				],
				"incentive": incentive_list,
			})

		structured_records.append({
			"vch_no": r.get("name"),
			"voucher_type": "Sales",
			"voucher_date": str(r.get("posting_date") or ""),
			"party_name": r.get("customer_name"),
			"address": address_list,
			"state": party_state,
			"pincode": addr_entry.get("pincode") or "",
			"country": addr_entry.get("country") or "India",
			"mobile_no": cstr(r.get("contact_mobile") or addr_entry.get("phone") or "").strip(),
			"email": cstr(r.get("contact_email") or addr_entry.get("email_id") or "").strip(),
			"gst_no": r.get("tax_id") or "",
			"tally_renewal": r.get("hbs_tally_renewal") or "",
			"no_of_users": r.get("hbs_no_of_users") or 0,
			"has_commission": r.get("hbs_has_commission") or 0,
			"commission_amount": flt(r.get("hbs_commission_amount") or 0),
			"net_total": round(flt(r.get("net_total")), 2),
			"grand_total": grand_total,
			"modified": str(r.get("modified") or ""),
			"items": items_list,
			"gst": gst_list,
		})

	frappe.response["success"] = True
	frappe.response["from_date"] = str(start)
	frappe.response["to_date"] = str(end)
	frappe.response["count"] = len(structured_records)
	frappe.response["records"] = structured_records


def _upsert_linked_address(customer_name, title, addr_text, state, country, pincode, gstin, is_primary):
	linked_names = frappe.get_all(
		"Dynamic Link",
		filters={"link_doctype": "Customer", "link_name": customer_name, "parenttype": "Address"},
		pluck="parent",
	)
	existing = None
	if linked_names:
		if is_primary:
			existing = frappe.db.get_value(
				"Address",
				{"name": ["in", linked_names], "is_primary_address": 1},
				"name",
			)
		if not existing:
			existing = frappe.db.get_value(
				"Address",
				{"name": ["in", linked_names], "address_title": title},
				"name",
			)

	if is_primary and linked_names:
		for aname in linked_names:
			if aname != existing:
				frappe.db.set_value("Address", aname, "is_primary_address", 0)

	fields = {
		"address_title": cstr(title or "")[:130],
		"address_type": "Billing",
		"address_line1": addr_text or state or "India",
		"city": state or "India",
		"state": state,
		"country": country or "India",
		"pincode": pincode or "",
		"hbs_gstin": gstin or "",
		"is_primary_address": 1 if is_primary else 0,
	}
	if existing:
		doc = frappe.get_doc("Address", existing)
		doc.update(fields)
		doc.save()
		return doc.name

	doc = frappe.get_doc({
		"doctype": "Address",
		**fields,
		"links": [{"link_doctype": "Customer", "link_name": customer_name}],
	})
	doc.insert()
	return doc.name


@frappe.whitelist(methods=["POST"])
def sync_customers(data=None, **kwargs):
	"""Upsert ERPNext Customers, Primary/Multi Addresses, and Primary Contact by master_id."""
	if not (frappe.has_permission("Customer", "create") and frappe.has_permission("Customer", "write")):
		frappe.throw(_("You are not authorized to import Customers."), frappe.PermissionError)

	if data is None and hasattr(frappe, "request") and frappe.request:
		raw = frappe.request.get_data(as_text=True)
		if raw:
			try:
				parsed = json.loads(raw)
			except ValueError:
				frappe.throw(_("Invalid JSON in request body."), frappe.ValidationError)
			data = parsed.get("data") if isinstance(parsed, dict) and "data" in parsed else parsed
	if data is None and "data" in kwargs:
		data = kwargs.get("data")
	if isinstance(data, str):
		try:
			data = json.loads(data)
		except ValueError:
			frappe.throw(_("Invalid JSON in 'data'."), frappe.ValidationError)
	if isinstance(data, dict):
		data = data["data"] if "data" in data else [data]
	if not isinstance(data, list):
		frappe.throw(_("Invalid payload: expected a list under 'data'."), frappe.ValidationError)

	cust_group, territory = _get_customer_defaults()

	created, updated, skipped = 0, 0, 0
	results = []

	for row in data:
		if not isinstance(row, dict):
			skipped += 1
			continue
		master_id = cstr(row.get("master_id") or "").strip()
		ledger_name = cstr(row.get("ledger_name") or "").strip()
		if not master_id or not ledger_name:
			skipped += 1
			results.append({"master_id": master_id, "status": "skipped", "reason": "Missing master_id or ledger_name"})
			continue

		gstin = cstr(row.get("gstin") or "").strip().upper()
		mobile_no = cstr(row.get("mobile_no") or "").strip()
		email = cstr(row.get("email") or "").strip()
		primary_addr = cstr(row.get("address") or "").strip()
		primary_state = cstr(row.get("state") or "").strip() or state_from_gstin(gstin)
		pincode = cstr(row.get("pincode") or "").strip()

		existing_cust = frappe.db.get_value("Customer", {"hbs_master_id": master_id}, "name")
		if not existing_cust:
			existing_cust = frappe.db.get_value("Customer", {"customer_name": ledger_name}, "name")

		if existing_cust:
			cust = frappe.get_doc("Customer", existing_cust)
			cust.customer_name = ledger_name
			cust.hbs_master_id = master_id
			if gstin:
				cust.tax_id = gstin
			if mobile_no:
				cust.mobile_no = mobile_no
			if email:
				cust.email_id = email
			cust.save()
			action = "updated"
			updated += 1
		else:
			cust = frappe.get_doc({
				"doctype": "Customer",
				"customer_name": ledger_name,
				"customer_type": "Company",
				"customer_group": cust_group,
				"territory": territory,
				"hbs_master_id": master_id,
				"tax_id": gstin or None,
				"mobile_no": mobile_no or None,
				"email_id": email or None,
			})
			cust.insert()
			action = "created"
			created += 1

		addr_count = 0
		if primary_addr or pincode:
			_upsert_linked_address(
				customer_name=cust.name,
				title=f"{ledger_name} - Primary",
				addr_text=primary_addr,
				state=primary_state,
				country="India",
				pincode=pincode,
				gstin=gstin,
				is_primary=True,
			)
			addr_count += 1

		for ma in row.get("multi_address") or []:
			if not isinstance(ma, dict):
				continue
			ma_name = cstr(ma.get("address_name") or "").strip()
			ma_addr = cstr(ma.get("address") or "").strip()
			ma_gstin = cstr(ma.get("gstin") or "").strip().upper()
			ma_state = cstr(ma.get("state") or "").strip() or state_from_gstin(ma_gstin)
			if not (ma_name and (ma_addr or ma_state)):
				continue
			_upsert_linked_address(
				customer_name=cust.name,
				title=f"{ledger_name} - {ma_name}",
				addr_text=ma_addr,
				state=ma_state,
				country=cstr(ma.get("country") or "India").strip(),
				pincode=cstr(ma.get("pincode") or "").strip(),
				gstin=ma_gstin,
				is_primary=False,
			)
			addr_count += 1

		if mobile_no or email:
			existing_contact_names = frappe.get_all(
				"Dynamic Link",
				filters={"link_doctype": "Customer", "link_name": cust.name, "parenttype": "Contact"},
				pluck="parent",
			)
			matched_contact = None
			if existing_contact_names:
				matched_contact = frappe.db.get_value(
					"Contact",
					{"name": ["in", existing_contact_names], "is_primary_contact": 1},
					"name",
				) or existing_contact_names[0]
			if matched_contact:
				cdoc = frappe.get_doc("Contact", matched_contact)
				if mobile_no:
					for p in (cdoc.phone_nos or []):
						p.is_primary_mobile_no = 1 if p.phone == mobile_no else 0
					if not any(p.phone == mobile_no for p in (cdoc.phone_nos or [])):
						cdoc.append("phone_nos", {"phone": mobile_no, "is_primary_mobile_no": 1})
				if email:
					for e in (cdoc.email_ids or []):
						e.is_primary = 1 if e.email_id == email else 0
					if not any(e.email_id == email for e in (cdoc.email_ids or [])):
						cdoc.append("email_ids", {"email_id": email, "is_primary": 1})
				cdoc.is_primary_contact = 1
				cdoc.save()
			else:
				_resolve_or_create_customer_contact(
					cust.name,
					{"contact_person": ledger_name, "party_name": ledger_name, "mobile": mobile_no, "email": email, "is_new_contact": 1},
				)

		results.append({"master_id": master_id, "customer": cust.name, "status": action, "addresses_synced": addr_count})

	return {"success": True, "created": created, "updated": updated, "skipped": skipped, "results": results}
