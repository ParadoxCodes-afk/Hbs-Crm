# Copyright (c) 2026, Hbs and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
import requests
import json
import datetime
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse


from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.rules import (
	compute_renewal_transition,
	extract_renewal_pi_and_prefix,
	format_tally_version,
	is_genuine_tally_serial,
)
from hbs_crm.hbs_crm.services.access_policy import is_owner_or_admin
from hbs_crm.hbs_crm.services.portal_sync import safe_parse_portal_date


def get_last_renewal_pi_info():
	"""Query highest renewal PI number in database."""
	rows = frappe.db.sql(
		"""
		SELECT pi_number FROM `tabHbs Tally Renewal`
		WHERE pi_number IS NOT NULL AND pi_number != ''
		ORDER BY creation DESC LIMIT 100
		""",
		as_dict=True
	)
	max_num = 0
	last_full_str = None
	for r in rows:
		val = (r.pi_number or "").strip()
		if not val:
			continue
		_, num, _ = extract_renewal_pi_and_prefix(val)
		if num > max_num:
			max_num = num
			last_full_str = val
	return max_num, last_full_str


def assign_renewal_pi_and_date(doc):
	"""Assign quotation date and increment renewal PI number checking both DB and Hbs CRM Settings."""
	today = frappe.utils.nowdate()
	if not getattr(doc, "quotation_date", None):
		doc.quotation_date = today
		if not doc.is_new():
			doc.db_set("quotation_date", today, update_modified=False)

	if not getattr(doc, "pi_number", None):
		admin_val = frappe.db.get_single_value("Hbs CRM Settings", "renewal_pi_number_order") or "HBS/PI/91957"
		last_gen_val = frappe.db.get_single_value("Hbs CRM Settings", "last_generated_renewal_pi_number")

		prefix, admin_num, suffix = extract_renewal_pi_and_prefix(admin_val)
		_, last_gen_num, _ = extract_renewal_pi_and_prefix(last_gen_val)
		last_db_num, _ = get_last_renewal_pi_info()

		next_num = max(admin_num, last_gen_num, last_db_num) + 1
		prefix_clean = prefix or "HBS/PI"
		if suffix:
			full_pi_number = f"{prefix_clean}/{next_num}/{suffix}"
		else:
			full_pi_number = f"{prefix_clean}/{next_num}"

		if not doc.is_new():
			doc.db_set("pi_number", full_pi_number, update_modified=False)
		doc.pi_number = full_pi_number

		# Only update last_generated_renewal_pi_number; preserve admin's base order in renewal_pi_number_order
		frappe.db.set_single_value("Hbs CRM Settings", "last_generated_renewal_pi_number", full_pi_number)


class HbsTallyRenewal(Document):
	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		if self.name is not None and not isinstance(self.name, str):
			self.name = str(self.name)

	def load_from_db(self):
		super().load_from_db()
		if self.name is not None and not isinstance(self.name, str):
			self.name = str(self.name)

	def normalize_select_fields(self):
		"""Gracefully handle legacy or unlisted select values from historical imports."""
		for df in self.meta.get_select_fields():
			val = self.get(df.fieldname)
			if not val or df.fieldname == "naming_series":
				continue
			options = [opt.strip() for opt in (df.options or "").split("\n") if opt.strip()]
			if options and val not in options:
				val_upper = str(val).strip().upper()
				matched = None
				for opt in options:
					if opt.upper() == val_upper:
						matched = opt
						break
				if matched:
					setattr(self, df.fieldname, matched)
				elif df.fieldname == "crm_stage":
					if "FOLLOW" in val_upper:
						setattr(self, df.fieldname, "IN FOLLOW-UP")
					elif "RESPOND" in val_upper:
						setattr(self, df.fieldname, "CUSTOMER NOT RESPONDING")
					elif "DEMO" in val_upper or "MEETING" in val_upper:
						setattr(self, df.fieldname, "DEMO/MEETING DONE")
					elif "LEAD" in val_upper:
						setattr(self, df.fieldname, "LEAD")
					elif "QUOTE" in val_upper or "QUOTATION" in val_upper:
						setattr(self, df.fieldname, "QUOTATION SENT")
					else:
						setattr(self, df.fieldname, "")

	def validate(self):
		self.normalize_select_fields()
		if self.tally_serial:
			self.tally_serial = str(self.tally_serial).strip()
		if self.tss_tally_serial:
			self.tss_tally_serial = str(self.tss_tally_serial).strip()

		# Sync serial numbers
		if self.tally_serial and not self.tss_tally_serial:
			self.tss_tally_serial = self.tally_serial
		elif self.tss_tally_serial and not self.tally_serial:
			self.tally_serial = self.tss_tally_serial

		self.validate_tally_serial()
		self.validate_no_duplicate_serial()

		# Initial fallback from import raw fields if empty
		if not self.license and (self.tally_parent or self.flavour):
			self.license = self.tally_parent or self.flavour
		if not self.flavour and self.tally_parent:
			self.flavour = self.tally_parent
		if not self.edition and self.flavour:
			self.edition = self.flavour

		# Preserve exact Tally Version from Product Version; fallback to product_ver / release if empty
		if self.tally_version:
			self.tally_version = str(self.tally_version).strip()
		elif self.product_ver:
			self.tally_version = str(self.product_ver).strip()
		elif self.release:
			self.tally_version = str(self.release).strip()

		if not self.product_ver and self.release:
			self.product_ver = str(self.release).strip()

		# Portal Contact Person defaults to Account / Company Name
		if not self.portal_contact and (self.cc_acc_name or self.portal_acc_name):
			self.portal_contact = self.cc_acc_name or self.portal_acc_name

		self.set_terms_defaults()
		self.auto_fill_quote_items()

		# Auto-assign quotation date and PI number if items exist and not in import
		is_import = getattr(self.flags, "in_import", False) or getattr(frappe.flags, "in_import", False)
		if getattr(self, "items", None) and len(self.items) > 0 and not is_import:
			self.quotation_date = frappe.utils.nowdate()
			if not getattr(self, "pi_number", None):
				assign_renewal_pi_and_date(self)

		self.calculate_totals()
		self.validate_executive_permission()
		self.validate_alteration_locks()
		if not self.is_new() and self.has_value_changed("customer") and not is_owner_or_admin():
			frappe.throw(_("Only Owner or Admin can edit Customer."), frappe.PermissionError)

		# Capture previous_tss_expiry_date and auto-stamp on renewal/status changes
		old_doc = self.get_doc_before_save() if not self.is_new() else None
		old_exp = old_doc.acc_expiry_date if old_doc else None
		new_exp = self.acc_expiry_date
		transition = compute_renewal_transition(
			old_exp=old_exp,
			new_exp=new_exp,
			old_status=old_doc.crm_status if old_doc else None,
			new_status=self.crm_status,
			existing_last_renewal_date=self.last_tss_renewal_date,
			today=frappe.utils.today(),
			last_renewal_manually_changed=bool(not self.is_new() and self.has_value_changed("last_tss_renewal_date")),
		)
		for fieldname, val in transition.items():
			setattr(self, fieldname, val)

		if old_exp and new_exp and str(old_exp) != str(new_exp):
			self.portal_expiry_date = self.acc_expiry_date

		self.sync_primary_contact_to_all_contacts()
		self.record_remark_activity()
		self.render_activity_html()
		self.render_old_remarks_html()

	def set_terms_defaults(self):
		"""Populate quotation terms and conditions defaults if not already present."""
		defaults = {
			"payment_terms": "100% advance along with confirm order.",
			"delivery": "2-3 working days.",
			"support": "3 Months Telephonic Support from invoice date.",
			"taxes": "All Inclusive",
			"validity": "ONE WEEK",
		}
		for field, default_value in defaults.items():
			if not getattr(self, field, None):
				setattr(self, field, default_value)

	# Map license keywords (case-insensitive) → Hbs Product item_name
	_LICENSE_TO_PRODUCT = {
		"gold":    "TALLY SOFTWARE SERVICES GOLD",
		"silver":  "TALLY SOFTWARE SERVICES SILVER",
		"auditor": "TALLY SOFTWARE SERVICES AUDITOR",
	}

	def auto_fill_quote_items(self):
		"""Auto-populate the items table with the matching TSS product on first save.
		Only fills when items is empty; never overwrites manual edits.
		"""
		if getattr(self, "items", None) and len(self.items) > 0:
			return  # already has items – don't overwrite

		license_raw = " ".join(filter(None, [
			getattr(self, "license", None),
			getattr(self, "flavour", None),
			getattr(self, "license_type", None),
			getattr(self, "tally_parent", None),
			getattr(self, "edition", None)
		])).strip().lower()

		product_name = None
		for keyword, prod in self._LICENSE_TO_PRODUCT.items():
			if keyword in license_raw:
				product_name = prod
				break

		if not product_name:
			return  # unknown license type – leave items empty

		prod = frappe.db.get_value(
			"Hbs Product", {"item_name": product_name, "is_active": 1},
			["name", "item_name", "rate", "tax", "hsn", "description"],
			as_dict=True,
		)
		if not prod:
			return

		# Use cc_amount as rate override if it was already set by import
		rate = frappe.utils.cint(self.cc_amount) or prod.rate

		self.append("items", {
			"item_name": prod.name,
			"description": "",
			"qty": 1,
			"rate": rate,
			"tax": prod.tax or 0,
			"hsn": prod.hsn or "",
			"discount_amount": 0,
		})

	def calculate_totals(self):
		"""Calculate totals and taxes without discount (discount disabled)."""
		if not getattr(self, "items", None):
			self.total_before_tax = 0
			self.total_tax = 0
			self.total_after_tax = 0
			self.final_total = 0
			return

		row_subtotals = []
		total_before_tax = 0
		for row in self.items:
			qty = frappe.utils.flt(row.qty) or 1
			rate = frappe.utils.flt(row.rate) or 0
			row_subtotal = qty * rate
			row_subtotals.append(row_subtotal)
			total_before_tax += row_subtotal

		total_tax = 0
		total_after_tax = 0

		for row, row_subtotal in zip(self.items, row_subtotals):
			tax_percent = frappe.utils.flt(row.tax) or 0
			tax_amt = (row_subtotal * tax_percent) / 100.0
			row_amount = row_subtotal + tax_amt

			row.tax_amount = tax_amt
			row.amount = row_amount

			total_tax += tax_amt
			total_after_tax += row_amount

		self.total_before_tax = total_before_tax
		self.total_tax = total_tax
		self.total_after_tax = total_before_tax
		self.final_total = int(frappe.utils.flt(total_before_tax + total_tax) + 0.5)
		is_import = getattr(self.flags, "in_import", False) or getattr(frappe.flags, "in_import", False)
		if self.final_total > 0 and not is_import:
			self.cc_amount = self.final_total

	def onload(self):
		self.render_activity_html()
		self.render_old_remarks_html()

	def validate_executive_permission(self):
		"""Ensure Executive 1 is defaulted on new docs and clear stale untagged Executive 2."""
		if self.is_new() and not self.crm_ex_1:
			user = frappe.session.user if frappe.session else "System"
			self.crm_ex_1 = user
		if self.crm_ex_1 and self.crm_ex_1.lower() != "untagged@hbsmail.in" and (self.crm_executive or "").lower() == "untagged@hbsmail.in":
			self.crm_executive = None

	def before_delete(self):
		"""Prevent regular users from deleting Hbs Tally Renewal records.
		Only Administrator, System Manager, or Owner in Hbs User Hierarchy can delete.
		"""
		user = frappe.session.user if frappe.session else "System"
		if not is_owner_or_admin(user):
			frappe.throw(
				_("Users are not permitted to delete Hbs Tally Renewal records. Only Owner or Administrator can delete."),
				title=_("Deletion Not Allowed")
			)

	def validate_alteration_locks(self):
		"""Enforce that non-admin/owner users can only alter cc_mobile on existing records."""
		if (
			self.is_new()
			or getattr(self.flags, "in_api_sync", False)
			or getattr(self.flags, "in_follow_up", False)
			or getattr(self.flags, "in_import", False)
			or getattr(frappe.flags, "in_import", False)
			or getattr(self.flags, "in_migrate", False)
			or getattr(self.flags, "in_takeover", False)
			or getattr(frappe.flags, "in_takeover", False)
		):
			return

		user = frappe.session.user if frappe.session else "System"
		if is_owner_or_admin(user):
			return

		# Fetch existing DB values
		old_doc = frappe.db.get_value(
			"Hbs Tally Renewal",
			self.name,
			[
				"tss_tally_serial", "license", "tally_version", "acc_expiry_date"
			],
			as_dict=True
		)
		if not old_doc:
			return

		# Check if locked fields were modified by normal user
		locked_fields = [
			("tss_tally_serial", "TSS Tally Serial"),
			("license", "License"),
			("tally_version", "Tally Version"),
			("acc_expiry_date", "TSS Expiry Date"),
		]

		for fn, label in locked_fields:
			old_val = str(old_doc.get(fn) or "").strip()
			new_val = str(self.get(fn) or "").strip()
			if old_val != new_val and old_val:
				frappe.throw(
					_("<b>Field Locked ({0})!</b><br>Serial, License, Version, and Expiry Date cannot be modified on saved records.").format(label),
					title=_("Alteration Restricted")
				)

		# Enforce additional discount lock for normal users
		old_discount = frappe.db.get_value("Hbs Tally Renewal", self.name, "additional_discount") or 0
		if frappe.utils.flt(self.additional_discount) != frappe.utils.flt(old_discount):
			frappe.throw(
				_("<b>Quote Locked!</b><br>Only Admin/Owner can change additional discount."),
				title=_("Alteration Restricted")
			)

		# Enforce old remarks lock for normal users
		old_remarks_val = frappe.db.get_value("Hbs Tally Renewal", self.name, "old_remarks") or ""
		if str(self.old_remarks or "").strip() != old_remarks_val.strip() and old_remarks_val.strip():
			frappe.throw(
				_("<b>Field Locked!</b><br>Only Admin/Owner can alter Old Remarks."),
				title=_("Alteration Restricted")
			)

	def validate_tally_serial(self):
		"""Validate that Tally Serial Number, if provided, conforms to genuine serial rules:
		1. Exactly 9 numeric digits
		2. Starts with '7'
		3. Digital root sum equals 9
		"""
		serial_to_check = self.tally_serial or self.tss_tally_serial
		if serial_to_check:
			raw_serial = str(serial_to_check).strip()
			if raw_serial.endswith(".0"):
				raw_serial = raw_serial[:-2].strip()
			if not is_genuine_tally_serial(raw_serial):
				frappe.throw(_("Invalid Serial Number"), title=_("Invalid Serial Number"))

			serial = "".join(filter(str.isdigit, raw_serial))
			self.tally_serial = serial
			self.tss_tally_serial = serial

	def validate_no_duplicate_serial(self):
		"""Block saving if any renewal for the same Tally serial exists in the database."""
		serial = self.tally_serial or self.tss_tally_serial
		if not serial:
			return

		dup = check_duplicate_renewal(serial, current_renewal_name=self.name)
		if dup:
			party = dup.get("cc_acc_name") or dup.get("cc_contact") or "this party"
			exec_name = dup.get("executive_full_name") or dup.get("crm_ex_1") or dup.get("owner") or "another executive"
			renewal_id = dup.get("name")
			creation_date = dup.get("creation_date") or ""

			msg = _(
				'<div style="border: 2px solid #ef4444; background-color: #fef2f2; padding: 15px; border-radius: 6px; font-family: sans-serif; text-align: left;">'
				'  <h4 style="color: #b91c1c; margin-top: 0; font-weight: bold; font-size: 16px; display: flex; align-items: center; gap: 8px;">'
				'    🚨 Active Duplicate Tally Serial Blocked!'
				'  </h4>'
				'  <hr style="border-top: 1px solid #fecaca; margin: 10px 0;">'
				'  <p style="margin: 0; font-size: 14px; line-height: 1.5; color: #1f2937;">'
				'    A renewal for Tally Serial <b>{0}</b> ({1}) has already been managed by <b>{2}</b> (Renewal #{3}).'
				'  </p>'
				'  <p style="margin: 8px 0 0 0; font-size: 14px; line-height: 1.5; color: #1f2937;">'
				'    Active follow-ups are ongoing (<b>{4}</b> days since last remark).'
				'  </p>'
				'  <p style="margin: 12px 0 0 0; font-size: 13px; font-style: italic; color: #b91c1c; font-weight: bold;">'
				'    You cannot save a duplicate renewal for this serial while follow-ups are active.'
				'  </p>'
				'</div>'
			).format(serial, party, exec_name, renewal_id, dup.get("days_inactive", 0))

			frappe.throw(msg, title=_("Duplicate Tally Serial Blocked"))

	def sync_primary_contact_to_all_contacts(self):
		"""Ensure mobile number, contact person, and email are preserved in All Contacts history."""
		name = (self.cc_contact or "").strip()
		mobile = (self.cc_mobile or "").strip()
		phone = (self.cc_phone or "").strip()
		email = (self.cc_email or "").strip()

		target_phone = mobile or phone

		if not name and not target_phone and not email:
			return

		if not getattr(self, "all_contacts", None):
			self.all_contacts = []

		phone_exists = False
		if target_phone:
			for row in self.all_contacts:
				if (row.contact_phone or "").strip() == target_phone:
					phone_exists = True
					if name and not (row.contact_name or "").strip():
						row.contact_name = name
					if email and not (row.contact_email or "").strip():
						row.contact_email = email
					break

		if target_phone and not phone_exists:
			self.append("all_contacts", {
				"contact_name": name,
				"contact_phone": target_phone,
				"contact_email": email,
			})
		elif not target_phone:
			has_match = any(
				(email and (r.contact_email or "").strip() == email) or
				(name and (r.contact_name or "").strip() == name)
				for r in self.all_contacts
			)
			if not has_match:
				self.append("all_contacts", {
					"contact_name": name,
					"contact_phone": "",
					"contact_email": email,
				})

	def record_remark_activity(self):
		"""Record new remark in Hbs Lead Activity child table."""
		if self.remarks and self.remarks.strip():
			self.flags.remark_recorded = True
			user_email = frappe.session.user if frappe.session and frappe.session.user else "System"
			new_remark = self.remarks.strip()
			self.flags.recorded_remark_text = new_remark
			self.append("custom_activities", {
				"user": user_email,
				"date_time": frappe.utils.now_datetime(),
				"remark": new_remark
			})
			self.last_remark = new_remark
			self.remarks = ""
		elif getattr(self, "custom_activities", None) and not self.last_remark:
			self.last_remark = self.custom_activities[-1].remark

	def render_old_remarks_html(self):
		"""Render old remarks text and activities into a formatted timeline."""
		html = []
		if self.old_remarks and self.old_remarks.strip():
			html.append(f'''
				<div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px 18px; margin-bottom: 16px;">
					<div style="font-weight: 600; font-size: 13px; color: #334155; margin-bottom: 8px;">
						📄 Imported Past Remarks (Last 2 Years)
					</div>
					<div style="white-space: pre-wrap; font-size: 13px; line-height: 1.6; color: #1e293b;">{self.old_remarks.strip()}</div>
				</div>
			''')

		if hasattr(self, "old_remarks_activities") and self.old_remarks_activities:
			html.append('<div style="font-weight: 600; font-size: 13px; color: #334155; margin-bottom: 8px;">📜 Remarks History Log</div>')
			html.append('<div class="old-remarks-timeline" style="border-left: 2px solid #cbd5e1; padding-left: 20px; margin-left: 8px;">')
			for row in self.old_remarks_activities:
				user = getattr(row, "user", None) or "Executive"
				dt = getattr(row, "date_time", None) or getattr(row, "creation", None)
				rem = getattr(row, "remark", None) or ""
				if rem:
					html.append(f'''
						<div style="margin-bottom: 12px;">
							<div style="font-size: 12px; color: #64748b;"><b>{user}</b> • {dt or ""}</div>
							<div style="background: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px 12px; font-size: 13px; color: #0f172a; margin-top: 3px; white-space: pre-wrap;">{rem}</div>
						</div>
					''')
			html.append('</div>')

		if not html:
			self.old_remarks_html = "<div style='color:#94a3b8; font-style:italic; padding:10px;'>No past remarks imported yet. Remarks imported via Excel with Serial Number will appear here.</div>"
		else:
			self.old_remarks_html = "".join(html)

	def render_activity_html(self):
		"""Render chronological All Activities timeline from custom_activities and DB."""
		raw_list = []

		if hasattr(self, "custom_activities") and self.custom_activities:
			for row in self.custom_activities:
				u = getattr(row, "user", None) or "System"
				dt = getattr(row, "date_time", None) or getattr(row, "creation", None)
				rem = getattr(row, "remark", None) or ""
				if rem:
					raw_list.append({"user": u, "date_time": dt, "remark": rem})

		if not self.is_new():
			db_activities = frappe.get_all(
				"Hbs Lead Activity",
				filters={"parent": self.name, "parenttype": "Hbs Tally Renewal", "parentfield": "custom_activities"},
				fields=["user", "date_time", "remark"]
			)
			for d in db_activities:
				rem = d.get("remark", "")
				if rem and not any(r["remark"] == rem for r in raw_list):
					raw_list.append({
						"user": d.get("user") or "System",
						"date_time": d.get("date_time"),
						"remark": rem
					})

		if not raw_list:
			self.activity = "<div style='color:#a0aec0; font-style:italic; padding:10px;'>No activities recorded yet. Click <b>+ Follow-up</b> to log notes.</div>"
			return

		sorted_list = sorted(raw_list, key=lambda item: str(item.get("date_time") or ""), reverse=True)

		user_tz = frappe.db.get_value("User", frappe.session.user, "time_zone") if (frappe.session and frappe.session.user) else None
		if not user_tz:
			user_tz = frappe.utils.get_system_timezone() or "Asia/Kolkata"

		html = ['<div class="activity-timeline" style="margin-top: 15px; margin-left: 10px; border-left: 2px solid #e2e8f0; padding-left: 24px; position: relative;">']
		for item in sorted_list:
			user_email = item.get("user") or "System"
			dt = item.get("date_time")
			remark_text = item.get("remark") or ""

			formatted_datetime = ""
			if dt:
				from zoneinfo import ZoneInfo
				from frappe.utils import get_datetime
				system_tz = frappe.utils.get_system_timezone() or "Asia/Kolkata"
				dt_obj = get_datetime(dt)
				if dt_obj.tzinfo is None:
					dt_obj = dt_obj.replace(tzinfo=ZoneInfo(system_tz))
				local_dt = dt_obj.astimezone(ZoneInfo(user_tz))
				formatted_datetime = frappe.utils.format_datetime(local_dt, "dd/MM/yyyy, HH:mm")

			html.append(f'''
				<div class="timeline-item" style="margin-bottom: 14px; position: relative;">
					<div style="position: absolute; left: -35px; top: 1px; background: #ffffff; padding: 2px;">
						<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#6c757d" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
							<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
						</svg>
					</div>
					<div style="font-size: 12.5px; color: #505a62; margin-bottom: 3px;">
						<b style="color: #1c2126; font-weight: 600;">{user_email}</b> <span style="color: #8d99a6;">commented • {formatted_datetime}</span>
					</div>
					<div style="background: #fcfcfc; border: 1px solid #d1d8dd; border-radius: 8px; padding: 10px 14px; font-size: 13px; color: #1c2126; white-space: pre-wrap; line-height: 1.35; box-shadow: 0 1px 2px rgba(0,0,0,0.02);">{remark_text.strip()}</div>
				</div>
			''')

		html.append('</div>')
		self.activity = "".join(html)

	def on_update(self):
		if self.crm_ex_1 and self.owner != self.crm_ex_1:
			frappe.db.set_value("Hbs Tally Renewal", self.name, "owner", self.crm_ex_1, update_modified=False)
			self.owner = self.crm_ex_1

		from hbs_crm.hbs_crm.activity_logger import log_executive_activity
		if getattr(self.flags, "in_calling_workspace", False):
			user = frappe.session.user if frappe.session and frappe.session.user else (self.crm_ex_1 or "Administrator")
		else:
			user = self.crm_ex_1 or (frappe.session.user if frappe.session and frappe.session.user else "Administrator")

		before = self.get_doc_before_save()
		has_remark = bool(getattr(self.flags, "remark_recorded", False) and getattr(self.flags, "recorded_remark_text", None))
		status_changed = bool(before and self.has_value_changed("crm_status"))
		fup_changed = bool(before and self.has_value_changed("follow_up_date") and self.follow_up_date)

		if has_remark or status_changed or fup_changed:
			detail_parts = []
			act_type = None
			status_before = None

			if has_remark:
				detail_parts.append(self.flags.recorded_remark_text)
				self.flags.remark_recorded = False

			if status_changed:
				old_st = before.crm_status
				new_st = self.crm_status
				status_before = old_st
				st_upper = (new_st or "").strip().upper()
				if st_upper in ("WON", "RENEWED", "SOLD", "CLOSED - WON"):
					act_type = "Deal Won"
				elif st_upper in ("LOST", "CLOSED - LOST"):
					act_type = "Deal Lost"
				else:
					act_type = act_type or "Status Change"
				detail_parts.append(f"Status: {old_st} ➔ {new_st}")

			if fup_changed:
				old_fu = before.follow_up_date
				new_fu = self.follow_up_date
				detail_parts.append(f"Follow-up: {new_fu}" + (f" (was {old_fu})" if old_fu else ""))

			if not act_type:
				if has_remark:
					act_type = "Follow-up Remark"
				else:
					act_type = "Follow-up Rescheduled"

			log_executive_activity(
				reference_doctype="Hbs Tally Renewal",
				reference_name=self.name,
				activity_type=act_type,
				details=" | ".join(detail_parts),
				party_name=self.cc_acc_name,
				user=user,
				contact_person=self.cc_contact,
				contact_phone=self.cc_mobile or self.cc_phone,
				follow_up_date=self.follow_up_date,
				status_before=status_before,
				status_after=self.crm_status,
			)


from hbs_crm.hbs_crm.doctype.hbs_tally_renewal import operations as _ops


@frappe.whitelist()
def check_duplicate_renewal(serial=None, current_renewal_name=None):
	"""Check if a renewal already exists for the given Tally serial number, regardless of status."""
	return _ops.check_duplicate_renewal(serial=serial, current_renewal_name=current_renewal_name)


@frappe.whitelist()
def take_over_renewal(renewal_name):
	"""Allow an executive to take over a dormant renewal, or a lost renewal without checking."""
	return _ops.take_over_renewal(renewal_name)


@frappe.whitelist()
def log_follow_up(name, follow_up_date=None, remark=None, crm_status=None, crm_stage=None, crm_lost_remarks=None):
	"""Save follow up note, update status/stage, and record to activity timeline."""
	return _ops.log_follow_up(
		name,
		follow_up_date=follow_up_date,
		remark=remark,
		crm_status=crm_status,
		crm_stage=crm_stage,
		crm_lost_remarks=crm_lost_remarks,
	)


from hbs_crm.hbs_crm.services.portal_sync import (
	build_tally_portal_url,
	check_portal_record,
	get_tally_portal_credentials,
	safe_parse_portal_date,
	sync_portal_batch_records,
)


@frappe.whitelist()
def check_portal(name, only_expiry=False):
	"""Check Tally Portal API using credentials from Hbs CRM Settings and populate fields.
	If only_expiry is True, only portal_expiry_date is updated (used on lead open).
	If only_expiry is False, all portal data fields are updated (used on manual portal sync).
	"""
	return check_portal_record(name, only_expiry=only_expiry)


@frappe.whitelist()
def assign_executive(name=None, names=None, executive_1=None, executive=None, executive_2=None):
	"""Assign executive directly on doc or multiple docs (Owner / Admin only)."""
	return _ops.assign_executive(name=name, names=names, executive_1=executive_1, executive=executive, executive_2=executive_2)


@frappe.whitelist()
def bulk_update_renewal_fields(names, updates=None, remark=None, quote_item=None, clear_calling=0, skip_assigned_calling=0):
	"""Bulk or quick update fields on Hbs Tally Renewal records (Owner / Admin only)."""
	return _ops.bulk_update_renewal_fields(
		names,
		updates=updates,
		remark=remark,
		quote_item=quote_item,
		clear_calling=clear_calling,
		skip_assigned_calling=skip_assigned_calling,
	)


@frappe.whitelist()
def get_calling_distribution_summary(selected_names=None):
	"""Return active calling assignment counts (today < calling_visible_date) per executive, plus conflicts for selected_names."""
	return _ops.get_calling_distribution_summary(selected_names=selected_names)


@frappe.whitelist()
def check_selected_portal(names):
	return _ops.check_selected_portal(names)


@frappe.whitelist()
def get_all_portal_sync_candidates():
	"""Return all Hbs Tally Renewal records eligible for Tally Portal API sync."""
	return _ops.get_all_portal_sync_candidates()


@frappe.whitelist()
def sync_portal_batch(names):
	"""Sync a batch of Hbs Tally Renewal records with Tally Portal API and return detailed per-record results."""
	return sync_portal_batch_records(names)


@frappe.whitelist()
def sync_all_portal_records():
	"""Sync all Hbs Tally Renewal records that have a tally_serial."""
	return _ops.sync_all_portal_records()


@frappe.whitelist()
def get_activity_html(name):
	"""Endpoint to return rendered All Activities timeline HTML to Desk UI."""
	if not name:
		return "<div style='color:#a0aec0; font-style:italic; padding:10px;'>No activities recorded yet. Click <b>+ Follow-up</b> to log notes.</div>"
	doc = frappe.get_doc("Hbs Tally Renewal", name)
	doc.render_activity_html()
	return doc.activity


@frappe.whitelist()
def check_user_hierarchy_role(user=None):
	"""Check if current or given user is Owner, Admin, or Manager safely without throwing permission errors."""
	if not user:
		user = frappe.session.user if frappe.session else "Administrator"
	return {
		"is_owner_or_admin": is_owner_or_admin(user),
		"is_manager": is_admin_owner_or_manager(user),
	}



# Shared auth/hierarchy helpers — single source of truth in utils.py
from hbs_crm.hbs_crm.utils import (
	is_owner_or_admin,
	is_admin_owner_or_manager,
	get_subordinates_from_hierarchy,
	get_logged_in_user_context,
)


@frappe.whitelist()
def get_overdue_renewal_summary():
	"""Return count and cutoff date of active renewals with no follow-up for >= 10 days and expiry on/before current month end."""
	return _ops.get_overdue_renewal_summary()


@frappe.whitelist()
def get_expiring_soon_renewal_summary():
	"""Return count, start date, and end date of unsold renewals expiring in the rolling next 7 days."""
	return _ops.get_expiring_soon_renewal_summary()




def get_permission_query_conditions(user=None):
	"""Permission query hook for Hbs Tally Renewal based on User Hierarchy."""
	if not user:
		user = frappe.session.user

	if is_owner_or_admin(user):
		return ""

	# Managers and Owners in Hbs User Hierarchy can see all renewals
	role_type = frappe.db.get_value("Hbs User Hierarchy", {"user": user}, "role_type")
	if role_type in ("Manager", "Owner"):
		return ""

	subordinates = get_subordinates_from_hierarchy(user)
	team_members = list(set([user] + subordinates))
	team_escaped = ", ".join([frappe.db.escape(u) for u in team_members])

	return f"`tabHbs Tally Renewal`.`crm_ex_1` IN ({team_escaped})"


def has_permission(doc, ptype="read", user=None):
	"""Permission hook for Hbs Tally Renewal."""
	if not user:
		user = frappe.session.user

	if is_owner_or_admin(user):
		return True

	if ptype == "import":
		return False

	# Managers in Hbs User Hierarchy can view, edit, email, and print all renewals
	role_type = frappe.db.get_value("Hbs User Hierarchy", {"user": user}, "role_type")
	if role_type in ("Manager", "Owner") and ptype in ("read", "write", "save", "email", "print"):
		return True

	if getattr(frappe.flags, "in_takeover", False):
		return True

	if not doc:
		return True

	subordinates = get_subordinates_from_hierarchy(user)
	team_members = set([user] + subordinates)
	if isinstance(doc, str):
		if not frappe.db.exists("Hbs Tally Renewal", doc):
			return True
		doc_obj = frappe.get_doc("Hbs Tally Renewal", doc)
	else:
		doc_obj = doc

	if getattr(doc_obj, "flags", None) and getattr(doc_obj.flags, "in_takeover", False):
		return True

	# 1. Check in-memory doc values or new doc creation
	if (
		ptype == "create"
		or (hasattr(doc_obj, "is_new") and doc_obj.is_new())
		or doc_obj.get("crm_ex_1") in team_members
		or doc_obj.get("owner") in team_members
	):
		return True

	# 2. For write/save/delete permissions on an existing doc, check DB state before alteration
	if ptype in ("write", "save", "delete"):
		doc_name = getattr(doc_obj, "name", None)
		if doc_name and frappe.db.exists("Hbs Tally Renewal", doc_name):
			db_val = frappe.db.get_value("Hbs Tally Renewal", doc_name, "crm_ex_1")
			if db_val in team_members:
				return True

	return False


def has_data_import_permission(doc=None, ptype="read", user=None):
	"""Only Administrator, System Manager, or Hierarchy Owner can use Data Import."""
	try:
		from hbs_crm.importer_patch import apply_data_import_patch
		apply_data_import_patch()
	except Exception:
		pass
	if not user:
		user = frappe.session.user
	return is_owner_or_admin(user)


@frappe.whitelist()
def get_old_remarks_html(name):
	"""Endpoint to return rendered Old Remarks HTML."""
	if not name:
		return "<div style='color:#94a3b8; font-style:italic; padding:10px;'>No past remarks imported yet.</div>"
	doc = frappe.get_doc("Hbs Tally Renewal", name)
	doc.render_old_remarks_html()
	return doc.old_remarks_html




from hbs_crm.hbs_crm.doctype.hbs_tally_renewal import comms as _comms
from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.comms import (
	DEFAULT_RENEWAL_EMAIL_BODY,
	DEFAULT_RENEWAL_EMAIL_SUBJECT,
	get_renewal_client_recipients,
	get_renewal_executive_context,
	get_renewal_quotation_pdf_attachment,
	render_renewal_email_for_doc,
)


@frappe.whitelist()
def get_renewal_email_template_defaults():
	"""Fetch default renewal quotation email settings configured in Hbs CRM Email Settings."""
	return _comms.get_renewal_email_template_defaults()


@frappe.whitelist()
def get_rendered_renewal_email_template(name):
	"""Render TSS quotation email subject and body using Hbs CRM Email Settings and doc fields."""
	return _comms.get_rendered_renewal_email_template(name)


@frappe.whitelist()
def get_renewal_quotation_html(name):
	"""Render the HBS Renewal Quotation print format to HTML for preview inside modal."""
	return _comms.get_renewal_quotation_html(name)


@frappe.whitelist()
def download_renewal_quotation_pdf(name, print_format=None):
	"""Download the renewal quotation as PDF with '{Account_Name}_Renewal_Quotation.pdf' filename."""
	return _comms.download_renewal_quotation_pdf(name, print_format=print_format)


@frappe.whitelist()
def send_manual_renewal_email(name, to_email, subject, message, cc_email=None, from_email=None, sender_name=None, extra_attachments=None, attach_print=1):
	"""Backend endpoint for sending interactive quotation email to client for Hbs Tally Renewal."""
	return _comms.send_manual_renewal_email(
		name,
		to_email,
		subject,
		message,
		cc_email=cc_email,
		from_email=from_email,
		sender_name=sender_name,
		extra_attachments=extra_attachments,
		attach_print=attach_print,
	)


@frappe.whitelist()
def assign_renewal_pi_number(renewal_name):
	"""Explicitly assign renewal PI number and quotation date to an Hbs Tally Renewal."""
	doc = frappe.get_doc("Hbs Tally Renewal", renewal_name)
	user = frappe.session.user
	if not is_owner_or_admin(user) and not has_permission(doc, "write", user):
		frappe.throw(_("Permission Denied"), title=_("Permission Denied"))

	assign_renewal_pi_and_date(doc)
	return {"pi_number": doc.pi_number, "quotation_date": doc.quotation_date}


@frappe.whitelist()
def send_bulk_renewal_email(names, subject_template, message_template, cc_email=None, from_email=None, sender_name=None, attach_print=1):
	"""Send batch quotation emails to multiple selected Hbs Tally Renewal records with Jinja template rendering."""
	return _comms.send_bulk_renewal_email(
		names,
		subject_template,
		message_template,
		cc_email=cc_email,
		from_email=from_email,
		sender_name=sender_name,
		attach_print=attach_print,
	)


from hbs_crm.hbs_crm.doctype.hbs_tally_renewal import importers as _importers


@frappe.whitelist()
def import_past_remarks_from_file(file_url, overwrite=0):
	"""Upload and process past remarks Excel (.xlsx / .xls), grouping by serial number and updating records."""
	return _importers.import_past_remarks_from_file(file_url, overwrite=overwrite)


@frappe.whitelist()
def import_renewals_from_excel(file_url):
	"""Custom fallback Excel importer for Hbs Tally Renewal records."""
	return _importers.import_renewals_from_excel(file_url)


@frappe.whitelist()
def update_secondary_data_from_excel(file_url):
	"""Update secondary data for Hbs Tally Renewal records from Excel."""
	return _importers.update_secondary_data_from_excel(file_url)


@frappe.whitelist()
def update_master_data_from_excel(file_url):
	"""Update Master Data (Portal tab & metrics) for Hbs Tally Renewal records from Excel."""
	return _importers.update_master_data_from_excel(file_url)


