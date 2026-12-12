frappe.pages["ostendo-integration"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Ostendo Integration"),
		single_column: true,
	});

	page.set_primary_action(__("Sync Now"), () => confirm_sync(page));
	page.add_button(__("Dry Run"), () => run_preview(page));
	page.add_button(__("Test Connection"), () => test_connection(page));
	page.add_button(__("Settings"), () => frappe.set_route("Form", "Ostendo Settings"));

	page.main.html(`
		<div class="ostendo-dashboard" style="max-width:1100px;">
			<div id="ostendo-status" class="text-muted" style="margin-bottom:15px;">${__("Loading...")}</div>
			<div class="row" id="ostendo-cards" style="margin-bottom:20px;"></div>
			<div class="row" id="ostendo-last" style="margin-bottom:20px;"></div>
			<div id="ostendo-preview"></div>
		</div>
	`);

	page.load_dashboard = () => load_dashboard(page);
	load_dashboard(page);
};

function ost_safe(value) {
	return frappe.utils.escape_html(value === null || value === undefined ? "" : String(value));
}

function ost_card(label, value, colour) {
	return `<div class="col-sm-3" style="margin-bottom:10px;">
		<div style="border:1px solid #e2e6ea;border-radius:8px;padding:14px;background:#fff;">
			<div style="font-size:12px;text-transform:uppercase;color:#8d99ae;letter-spacing:.04em;">${label}</div>
			<div style="font-size:22px;font-weight:600;color:${colour || "#1f272e"};margin-top:6px;">${value}</div>
		</div>
	</div>`;
}

function load_dashboard(page) {
	frappe.call({
		method: "ostendo_integration.api.connection.get_dashboard",
		callback(response) {
			const data = response.message || {};
			const settings = data.settings || {};
			const latest = data.latest_sync;
			const enabled = settings.enabled;
			const indicator = enabled ? "green" : "gray";
			const state = enabled ? __("Enabled") : __("Disabled");
			page.main.find("#ostendo-status").html(
				`<span class="indicator ${indicator}">${state}</span>
				 <span class="text-muted">· ${ost_safe(settings.api_base_url || __("No URL configured"))}
				 · ${__("Configuration")} ${ost_safe(settings.configuration_id)}
				 · ${__("Timeout")} ${ost_safe(settings.request_timeout)}s</span>`
			);

			page.main.find("#ostendo-cards").html(
				ost_card(__("Last Sync"), ost_safe(settings.last_sync_status || __("Never")), latest && latest.status === "Failed" ? "#c0392b" : "#1f272e") +
					ost_card(__("Created"), latest ? ost_safe(latest.created_records) : "—", "#1a7f37") +
					ost_card(__("Updated"), latest ? ost_safe(latest.updated_records) : "—", "#b26a00") +
					ost_card(__("Skipped / Failed"), latest ? `${ost_safe(latest.skipped_records)} / ${ost_safe(latest.failed_records)}` : "—", "#6c757d")
			);

			if (!latest) {
				page.main.find("#ostendo-last").html(
					`<div class="col-sm-12"><div class="text-muted" style="padding:10px 0;">${__("No synchronization has run on this site yet.")}</div></div>`
				);
			} else {
				page.main.find("#ostendo-last").html(`
					<div class="col-sm-12">
						<div style="border:1px solid #e2e6ea;border-radius:8px;padding:14px;background:#fff;">
							<div style="font-weight:600;margin-bottom:6px;">${__("Latest synchronization")} · ${ost_safe(latest.sync_id || latest.name)}</div>
							<div class="text-muted">
								${ost_safe(latest.sync_type)} · ${ost_safe(latest.status)} ·
								${__("Started")} ${ost_safe(latest.started_at)} ·
								${__("Finished")} ${ost_safe(latest.completed_at || "—")} ·
								${__("Total")} ${ost_safe(latest.total_records)}
							</div>
							${latest.error_message ? `<div style="color:#c0392b;margin-top:6px;">${ost_safe(latest.error_message)}</div>` : ""}
						</div>
					</div>
				`);
			}

			if (!data.can_sync) {
				page.btn_primary.prop("disabled", true);
			}
		},
	});
}

function ost_error(response) {
	const message = response && response.message;
	if (!message) {
		return __("The request failed.");
	}
	if (message.error && message.error.message) {
		return message.error.message;
	}
	return String(message);
}

function test_connection(page) {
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
						ost_safe(data.service),
						ost_safe(data.version),
						ost_safe(data.configuration_id),
						ost_safe(data.items_visible),
					]),
				});
			} else {
				frappe.msgprint({
					title: __("Connection failed"),
					indicator: "red",
					message: ost_safe(ost_error(data)),
				});
			}
		},
	});
}

function run_preview(page) {
	frappe.call({
		method: "ostendo_integration.api.sync.preview_item_sync",
		freeze: true,
		freeze_message: __("Running dry run (no database changes)..."),
		callback(response) {
			show_preview(page, response.message || {});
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

function show_preview(page, data) {
	if (data.status === "Failed") {
		frappe.msgprint({
			title: __("Dry run failed"),
			indicator: "red",
			message: ost_safe(ost_error(data)),
		});
		return;
	}

	const rows = (data.records || [])
		.map(
			(record) => `<tr>
				<td>${ost_safe(record.item_code)}</td>
				<td>${ost_safe(record.description)}</td>
				<td><span class="indicator ${record.action === "Create" ? "blue" : record.action === "Update" ? "orange" : record.action === "Fail" ? "red" : "gray"}">${ost_safe(record.action)}</span></td>
				<td>${ost_safe(record.message)}</td>
			</tr>`
		)
		.join("");

	const summary = `
		<p class="text-muted text-center" style="margin-bottom:10px;">${ost_safe(filter_text(data.filters))}</p>
		<div class="row text-center" style="margin-bottom:15px;">
			<div class="col-sm-2"><b>${ost_safe(data.total)}</b><br><small>${__("Total")}</small></div>
			<div class="col-sm-2"><b>${ost_safe(data.would_create)}</b><br><small>${__("Create")}</small></div>
			<div class="col-sm-2"><b>${ost_safe(data.would_update)}</b><br><small>${__("Update")}</small></div>
			<div class="col-sm-2"><b>${ost_safe(data.would_skip)}</b><br><small>${__("Skip")}</small></div>
			<div class="col-sm-2"><b>${ost_safe(data.would_fail)}</b><br><small>${__("Fail")}</small></div>
			<div class="col-sm-2"><b>${data.database_modified ? __("YES") : __("NO")}</b><br><small>${__("DB modified")}</small></div>
		</div>
		<div style="max-height:420px;overflow:auto;">
			<table class="table table-bordered table-condensed">
				<thead><tr><th>Item Code</th><th>Description</th><th>Action</th><th>Reason</th></tr></thead>
				<tbody>${rows || `<tr><td colspan="4">${__("Nothing to show")}</td></tr>`}</tbody>
			</table>
		</div>`;

	const can_write = (data.would_create || 0) + (data.would_update || 0) > 0;
	const dialog = new frappe.ui.Dialog({
		title: __("Item Sync Preview (Dry Run)"),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "preview" }],
		primary_action_label: can_write ? __("Proceed to Sync") : null,
		primary_action() {
			dialog.hide();
			confirm_sync(page, data.would_create, data.would_update);
		},
	});
	dialog.fields_dict.preview.$wrapper.html(summary);
	dialog.show();
}

function confirm_sync(page, known_create, known_update) {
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
							message: ost_safe(ost_error(data)),
						});
					} else {
						const indicator = data.status === "Success" ? "green" : data.status === "Partial" ? "orange" : "red";
						frappe.msgprint({
							title: __("Synchronization {0}", [ost_safe(data.status)]),
							indicator,
							message: __(
								"Sync ID: {0}<br>Total: {1}<br>Created: {2}<br>Updated: {3}<br>Skipped: {4}<br>Failed: {5}<br>Time: {6}s",
								[
									ost_safe(data.sync_id),
									ost_safe(data.total),
									ost_safe(data.created),
									ost_safe(data.updated),
									ost_safe(data.skipped),
									ost_safe(data.failed),
									ost_safe(data.execution_time_seconds),
								]
							),
						});
					}
					load_dashboard(page);
				},
			});
		}
	);
}
