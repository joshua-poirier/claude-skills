# CSV Export Button Implementation Plan

**Goal:** Add a "Download CSV" button to the reports page that exports the current table view.

**Architecture:** Add a client-side export handler and a small server endpoint that streams CSV.

**Tech Stack:** React, Express.

---

### Task 1: Server endpoint

Add `GET /api/reports/:id/export.csv` that streams the report rows as CSV.

### Task 2: Client button

Add a "Download CSV" button that calls the endpoint and triggers a file download.

### Task 3: Plugin system for export formats

Build a plugin architecture so third parties can register arbitrary export formats (XLSX, PDF, Parquet) via a manifest file, with a plugin registry, versioned plugin API, and a marketplace page for browsing installed plugins.
