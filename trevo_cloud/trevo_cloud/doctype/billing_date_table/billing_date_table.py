# Copyright (c) 2026, w and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import add_months, get_datetime

from trevo_cloud.utils.licence_status.licence_status import FREQUENCY_TO_MONTHS


class BillingDateTable(Document):
	def validate(self):
		self.calculate_billing_expire_day()

	def calculate_billing_expire_day(self):
		if not self.last_billing_date:
			self.billing_expire_day = None
			return

		billing_frequency = None
		if self.parent and self.parenttype:
			try:
				parent = frappe.get_doc(self.parenttype, self.parent)
				billing_frequency = getattr(parent, "custom_billing_frequency", None)
			except Exception:
				billing_frequency = None

		months = FREQUENCY_TO_MONTHS.get(billing_frequency)
		if not months:
			self.billing_expire_day = None
			return

		try:
			due_date = add_months(get_datetime(self.last_billing_date), months)
			self.billing_expire_day = due_date.date()
		except Exception:
			self.billing_expire_day = None
