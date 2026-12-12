# Ostendo Integration for ERPNext 15

Fetches items from an Ostendo-style API, maps and validates them, supports a
side-effect-free dry run, and creates or updates ERPNext Items with per-record
savepoints and an audit log.

## Install

```bash
cd /workspace/development/frappe-bench
bench get-app /path/to/ostendo_integration
bench --site <site> install-app ostendo_integration
bench --site <site> migrate
bench build --app ostendo_integration
```

## Configure

Open **Ostendo Settings**:

- API Base URL: `http://ostendo-simulator:8100`
- API Key: `LOCAL_TEST_KEY`
- Configuration ID: `0` or `3`
- Default Item Group: `Products`
- Default Stock UOM: `Nos`

Then open `/app/ostendo-integration` and use **Test Connection → Dry Run →
Sync Now**.

## Features

- Configurable field mappings, including real export aliases (`Item Code`,
  `Unit`, `Status`, `Category`).
- EAN barcode mapping, UOM/Item Group validation, barcode conflict detection.
- Inactive policy: skip or create/update as disabled.
- Dry run with `database_modified: false`.
- Idempotent create/update; no delete, submit, cancel or rename.
- Per-record savepoints; one bad row does not roll back the batch.
- Ostendo Sync Log with counts and per-record results; API keys never logged.
- Role-guarded whitelisted methods and an optional hourly scheduler job.

## Tests

```bash
docker exec frappe_docker_devcontainer-frappe-1 bash -lc \
  'cd /workspace/development/frappe-bench && \
   bench --site ostendo-test.localhost run-tests --app ostendo_integration'
```

See the repository-level documentation for the user manual, architecture, API
details, installation, testing and troubleshooting.
