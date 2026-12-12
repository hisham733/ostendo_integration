from frappe.model.document import Document


class OstendoSyncLog(Document):
    def before_insert(self) -> None:
        if not self.sync_id:
            self.sync_id = self.name
