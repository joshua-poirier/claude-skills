# CSV Export Button Implementation Plan

**Goal:** Add a "Download CSV" button to the reports page that exports the current table view.

**Architecture:** Add a client-side export handler and a small server endpoint that streams CSV.

**Tech Stack:** React, Express.

---

### Task 1: Server endpoint

Add `GET /api/reports/:id/export.csv` that streams the report rows as CSV.

### Task 2: Client button

Add a "Download CSV" button that calls the endpoint and triggers a file download.
