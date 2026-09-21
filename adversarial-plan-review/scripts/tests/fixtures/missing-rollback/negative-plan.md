# Add Bulk User Deletion Endpoint Implementation Plan

**Goal:** Add an admin endpoint that permanently deletes all accounts matching a filter.

**Architecture:** Add a new route and a DB migration that drops the `deleted_at` soft-delete column in favor of hard deletes.

**Tech Stack:** Postgres, Express.

---

### Task 1: Migration — drop soft-delete column

Run `ALTER TABLE users DROP COLUMN deleted_at;` and switch all queries to hard `DELETE FROM users WHERE id = ANY($1)`.

**Rollback:** Before running the migration, export the full `users` table to `backups/users-pre-migration.csv`. If the migration needs to be reversed, re-create the `deleted_at` column and restore rows from the backup file.

### Task 2: Admin endpoint

Add `POST /admin/users/bulk-delete` that accepts a filter and calls the hard-delete query directly.
