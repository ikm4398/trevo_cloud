# Copyright (c) 2026, w and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime
from frappe.model.naming import make_autoname


class ERPLicence(Document):

    def autoname(self):
        year = now_datetime().year
        self.name = make_autoname(f"TC-LICENCE-{year}-.#####")