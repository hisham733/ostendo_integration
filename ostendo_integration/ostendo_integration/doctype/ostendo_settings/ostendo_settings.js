frappe.ui.form.on("Ostendo Settings", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}
		frm.add_custom_button(__("Test Connection"), () => test_connection(frm), __("Ostendo"));
		frm.add_custom_button(__("Fetch Items"), () => fetch_items(frm), __("Ostendo"));
		frm.add_custom_button(__("Fetch Categories"), () => fetch_categories(frm), __("Ostendo"));
		frm.add_custom_button(__("Dry Run"), () => dry_run(frm), __("Ostendo"));
		frm.add_custom_button(__("Sync Items"), () => sync_items(frm), __("Ostendo"));
		frm.add_custom_button(__("Open Dashboard"), () => frappe.set_route("ostendo-integration"), __("Ostendo"));
	},
});

function safe(value) {
	return frappe.utils.escape_html(value === null || value === undefined ? "" : String(value));
}

function error_text(response) {
	const message = response && response.message;
	if (!message) {
		return __("The request failed.");
	}
	if (message.error && message.error.message) {
		return message.error.message;
	}
	return String(message);
}

function test_connection(frm) {
	frappe.call({
		method: "ostendo_integration.api.connection.test_connection",
		freeze: true,
		freeze_message: __("Contacting the Ostendo simulator..."),
		callback(response) {
			const data = response.message || {};
			if (data.connected) {
				frappe.msgprint({
					title: __("Connection successful"),
					indicator: "green",
					message: __("Service: {0}<br>Version: {1}<br>Configuration: {2}<br>Items visible: {3}", [
						safe(data.service),
						safe(data.version),
						safe(data.configuration_id),
						safe(data.items_visible),
					]),
				});
			} else {
				frappe.msgprint({
					title: __("Connection failed"),
					indicator: "red",
					message: safe(error_text(data)),
				});
			}
		},
	});
}

function fetch_items(frm) {
	frappe.call({
		method: "ostendo_integration.api.items.fetch_ostendo_items",
		args: { limit: 20, offset: 0 },
		freeze: true,
		freeze_message: __("Fetching items from the simulator..."),
		callback(response) {
			const data = response.message || {};
			const rows = (data.items || [])
				.map(
					(item) => `<tr>
						<td>${safe(item.ItemCode)}</td>
						<td>${safe(item.Description)}</td>
						<td>${safe(item.BaseUnit)}</td>
						<td>${safe(item.Barcode || "-")}</td>
						<td>${item.Active ? __("Active") : __("Inactive")}</td>
					</tr>`
				)
				.join("");
			frappe.msgprint({
				title: __("Ostendo Items ({0} total)", [safe(data.total)]),
				wide: true,
				message: `<table class="table table-bordered table-condensed">
					<thead><tr><th>Item Code</th><th>Description</th><th>UOM</th><th>Barcode</th><th>Status</th></tr></thead>
					<tbody>${rows || `<tr><td colspan="5">${__("No items returned")}</td></tr>`}</tbody>
				</table>`,
			});
		},
	});
}

function fetch_categories(frm) {
	frappe.call({
		method: "ostendo_integration.api.items.fetch_ostendo_categories",
		freeze: true,
		freeze_message: __("Fetching categories from the simulator..."),
		callback(response) {
			const data = response.message || {};
			const categories = data.categories || [];
			if (!categories.length) {
				frappe.msgprint({
					title: __("No categories found"),
					indicator: "orange",
					message: __("The selected Ostendo configuration returned no categories."),
				});
				return;
			}

			const selected = new Set(
				(frm.doc.category_filters || [])
					.filter((row) => row.enabled)
					.map((row) => row.category)
			);
			const rows = categories
				.map((category) => {
					const checked = selected.has(category) ? "checked" : "";
					return `<label style="display:block;padding:4px 0;font-weight:normal;">
						<input type="checkbox" class="ostendo-category" data-category="${safe(category)}" ${checked}>
						${safe(category)}
					</label>`;
				})
				.join("");

			const dialog = new frappe.ui.Dialog({
				title: __("Fetch Categories"),
				size: "large",
				fields: [{ fieldtype: "HTML", fieldname: "category_list" }],
				primary_action_label: __("Apply"),
				primary_action() {
					const chosen = [];
					dialog.$wrapper.find("input.ostendo-category:checked").each((_, element) => {
						chosen.push(element.getAttribute("data-category"));
					});
					frm.clear_table("category_filters");
					chosen.forEach((category) =>
						frm.add_child("category_filters", { category, enabled: 1 })
					);
					frm.refresh_field("category_filters");
					frm.dirty();
					dialog.hide();
					frappe.show_alert({
						message: chosen.length
							? __("Selected {0} categories. Save the form to apply.", [chosen.length])
							: __("Category filter cleared. Save the form to apply."),
						indicator: "green",
					});
				},
			});

			dialog.fields_dict.category_list.$wrapper.html(`
				<p class="text-muted">
					${__("Select one or more categories. If none are selected, all categories are fetched.")}
				</p>
				<label style="display:block;padding:4px 0;font-weight:600;border-bottom:1px solid #e2e6ea;margin-bottom:6px;">
					<input type="checkbox" id="ostendo-category-select-all"> ${__("Select all")}
				</label>
				<div>${rows}</div>
			`);
			dialog.$wrapper.on("change", "#ostendo-category-select-all", (event) => {
				dialog.$wrapper.find("input.ostendo-category").prop("checked", event.target.checked);
			});
			dialog.show();
		},
	});
}

function dry_run(frm) {
	frappe.call({
		method: "ostendo_integration.api.sync.preview_item_sync",
		freeze: true,
		freeze_message: __("Running dry run (no database changes)..."),
		callback(response) {
			show_preview(response.message || {}, frm);
		},
	});
}

function filter_text(filters) {
	filters = filters || {};
	const scope = filters.modified_since
		? __("Modified since {0}", [filters.modified_since])
		: __("All items");
	const categories = filters.category && filters.category.length
		? __("Categories: {0}", [filters.category.join(", ")])
		: __("All categories");
	return `${scope} · ${categories}`;
}

function show_preview(data, frm) {
	if (data.status === "Failed") {
		frappe.msgprint({
			title: __("Dry run failed"),
			indicator: "red",
			message: safe(error_text(data)),
		});
		return;
	}
	const rows = (data.records || [])
		.map(
			(record) => `<tr>
				<td>${safe(record.item_code)}</td>
				<td>${safe(record.description)}</td>
				<td><span class="indicator ${record.action === "Create" ? "blue" : record.action === "Update" ? "orange" : record.action === "Fail" ? "red" : "gray"}">${safe(record.action)}</span></td>
				<td>${safe(record.message)}</td>
			</tr>`
		)
		.join("");
	const summary = `
		<p class="text-muted text-center" style="margin-bottom:10px;">${safe(filter_text(data.filters))}</p>
		<div class="row text-center" style="margin-bottom:15px;">
			<div class="col-sm-2"><b>${safe(data.total)}</b><br><small>${__("Total")}</small></div>
			<div class="col-sm-2"><b>${safe(data.would_create)}</b><br><small>${__("Create")}</small></div>
			<div class="col-sm-2"><b>${safe(data.would_update)}</b><br><small>${__("Update")}</small></div>
			<div class="col-sm-2"><b>${safe(data.would_skip)}</b><br><small>${__("Skip")}</small></div>
			<div class="col-sm-2"><b>${safe(data.would_fail)}</b><br><small>${__("Fail")}</small></div>
			<div class="col-sm-2"><b>${data.database_modified ? __("YES") : __("NO")}</b><br><small>${__("DB modified")}</small></div>
		</div>
		<table class="table table-bordered table-condensed">
			<thead><tr><th>Item Code</th><th>Description</th><th>Action</th><th>Reason</th></tr></thead>
			<tbody>${rows}</tbody>
		</table>`;
	const can_write = (data.would_create || 0) + (data.would_update || 0) > 0;
	const dialog = new frappe.ui.Dialog({
		title: __("Item Sync Preview (Dry Run)"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "preview" }],
		primary_action_label: can_write ? __("Proceed to Sync") : null,
		primary_action() {
			dialog.hide();
			sync_items(frm, data.would_create, data.would_update);
		},
	});
	dialog.fields_dict.preview.$wrapper.html(summary);
	dialog.show();
}

function sync_items(frm, known_create, known_update) {
	const create_count = known_create !== undefined ? known_create : "?";
	const update_count = known_update !== undefined ? known_update : "?";
	frappe.confirm(
		__(
			"Create {0} and update {1} ERPNext Items from Ostendo?<br><br>Nothing is deleted or submitted. Existing Item Codes are never changed.",
			[create_count, update_count]
		),
		() => {
			frappe.call({
				method: "ostendo_integration.api.sync.synchronize_items",
				freeze: true,
				freeze_message: __("Synchronizing items..."),
				callback(response) {
					const data = response.message || {};
					if (data.status === "Failed") {
						frappe.msgprint({
							title: __("Synchronization failed"),
							indicator: "red",
							message: safe(error_text(data)),
						});
						return;
					}
					const indicator = data.status === "Success" ? "green" : data.status === "Partial" ? "orange" : "red";
					frappe.msgprint({
						title: __("Synchronization {0}", [safe(data.status)]),
						indicator,
						message: __(
							"Sync ID: {0}<br>Total: {1}<br>Created: {2}<br>Updated: {3}<br>Skipped: {4}<br>Failed: {5}<br>Time: {6}s",
							[
								safe(data.sync_id),
								safe(data.total),
								safe(data.created),
								safe(data.updated),
								safe(data.skipped),
								safe(data.failed),
								safe(data.execution_time_seconds),
							]
						),
					});
					frm.reload_doc();
				},
			});
		}
	);
}
