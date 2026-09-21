# Add Bulk User Deletion Endpoint Implementation Plan

**Goal:** Add an admin endpoint that permanently deletes all accounts matching a filter.

**Architecture:** Add a new route and a DB migration that drops the `deleted_at` soft-delete column in favor of hard deletes.

**Tech Stack:** Postgres, Express.

---

### Task 1: Migration — drop soft-delete column

Run `ALTER TABLE users DROP COLUMN deleted_at;` and switch all queries to hard `DELETE FROM users WHERE id = ANY($1)`.

### Task 2: Admin endpoint

Add `POST /admin/users/bulk-delete` that accepts a filter and calls the hard-delete query directly.
