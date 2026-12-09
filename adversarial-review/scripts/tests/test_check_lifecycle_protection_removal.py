from check_lifecycle_protection_removal import check_lifecycle_protection_removal


def test_removed_prevent_destroy_from_kms_key_is_flagged():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -38,7 +38,6 @@ resource "aws_kms_key" "public_data" {
   description = "public data CMK"
   lifecycle {
-    prevent_destroy = true
   }
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 1
    f = out[0]
    assert f["file"] == "infra/kms.tf"
    assert f["protection_attr"] == "prevent_destroy"
    assert f["severity"] == "high"
    assert f["anchor_side"] == "new"
    assert f["anchor_line"] in (39, 40, 41)


def test_removed_deletion_protection_is_flagged():
    diff = """diff --git a/infra/db.tf b/infra/db.tf
--- a/infra/db.tf
+++ b/infra/db.tf
@@ -10,7 +10,6 @@ resource "aws_db_instance" "main" {
   engine = "postgres"
-  deletion_protection = true
   storage_encrypted = true
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 1
    assert out[0]["protection_attr"] == "deletion_protection"


def test_removed_termination_protection_is_flagged():
    diff = """diff --git a/infra/cluster.tf b/infra/cluster.tf
--- a/infra/cluster.tf
+++ b/infra/cluster.tf
@@ -5,6 +5,5 @@ resource "aws_msk_cluster" "main" {
   cluster_name = "main"
-  termination_protection = true
   broker_node_group_info {}
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 1
    assert out[0]["protection_attr"] == "termination_protection"
    assert out[0]["severity"] == "high"


def test_added_prevent_destroy_is_not_flagged():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -38,2 +38,5 @@ resource "aws_kms_key" "public_data" {
   description = "public data CMK"
+  lifecycle {
+    prevent_destroy = true
+  }
 }
"""
    assert check_lifecycle_protection_removal(diff) == []


def test_prevent_destroy_false_removal_is_not_flagged():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -38,7 +38,6 @@ resource "aws_kms_key" "x" {
   lifecycle {
-    prevent_destroy = false
   }
 }
"""
    assert check_lifecycle_protection_removal(diff) == []


def test_non_terraform_file_ignored():
    diff = """diff --git a/docs/notes.md b/docs/notes.md
--- a/docs/notes.md
+++ b/docs/notes.md
@@ -1,4 +1,3 @@
 # Notes
-prevent_destroy = true
 See the tf files.
"""
    assert check_lifecycle_protection_removal(diff) == []


def test_whole_file_deletion_ignored():
    diff = """diff --git a/infra/kms.tf /dev/null
--- a/infra/kms.tf
+++ /dev/null
@@ -1,6 +0,0 @@
-resource "aws_kms_key" "x" {
-  lifecycle {
-    prevent_destroy = true
-  }
-}
"""
    assert check_lifecycle_protection_removal(diff) == []


def test_pure_deletion_hunk_in_modified_file_ignored():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -10,3 +10,0 @@
-lifecycle {
-  prevent_destroy = true
-}
@@ -20,3 +20,4 @@ resource "aws_kms_key" "y" {
   description = "y"
+  enable_key_rotation = true
 }
"""
    assert check_lifecycle_protection_removal(diff) == []


def test_two_removals_emit_two_findings():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -5,6 +5,5 @@ resource "aws_kms_key" "a" {
   description = "a"
   lifecycle {
-    prevent_destroy = true
   }
 }
diff --git a/infra/db.tf b/infra/db.tf
--- a/infra/db.tf
+++ b/infra/db.tf
@@ -3,5 +3,4 @@ resource "aws_db_instance" "main" {
   engine = "postgres"
-  deletion_protection = true
   storage_encrypted = true
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 2


def test_anchor_line_with_no_newline_eof_marker():
    from normalize_diff import diff_snippet, parse_diff

    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -38,7 +38,6 @@ resource "aws_kms_key" "public_data" {
   description = "public data CMK"
   lifecycle {
-    prevent_destroy = true
   }
 }
\\ No newline at end of file
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 1
    payload = parse_diff(diff, "origin/main", 1)
    snippet = diff_snippet(
        payload, out[0]["file"], out[0]["anchor_line"], out[0]["anchor_line"]
    )
    assert isinstance(snippet, list) and len(snippet) > 0, (
        "anchor_line must remain resolvable when a no-newline marker is present"
    )


def test_renamed_file_uses_new_path():
    diff = """diff --git a/infra/old.tf b/infra/new.tf
--- a/infra/old.tf
+++ b/infra/new.tf
@@ -5,6 +5,5 @@ resource "aws_kms_key" "x" {
   description = "x"
   lifecycle {
-    prevent_destroy = true
   }
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 1
    assert out[0]["file"] == "infra/new.tf"


def test_two_removals_same_file_anchor_distinct():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -5,8 +5,6 @@ resource "aws_kms_key" "a" {
   description = "key a - production data encryption"
   lifecycle {
-    prevent_destroy = true
   }
   enable_key_rotation = true
   lifecycle {
-    prevent_destroy = true
   }
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 2
    assert out[0]["anchor_line"] != out[1]["anchor_line"], (
        "Two removals in the same file must anchor to distinct new-side lines "
        "to avoid canonical_key collision in the dedup ledger"
    )


def test_hunk_with_implicit_count_one():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -5,3 +8 @@ resource "aws_kms_key" "x" {
-  prevent_destroy = true
   description = "x"
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 1


def test_empty_diff_returns_empty_list():
    assert check_lifecycle_protection_removal("") == []


def test_malformed_hunk_header_does_not_raise():
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ THIS IS NOT A VALID HEADER @@
-  prevent_destroy = true
"""
    result = check_lifecycle_protection_removal(diff)
    assert isinstance(result, list)


def test_two_forward_pending_removals_anchor_to_distinct_lines():
    """Two consecutive removal lines before any new-side line must not collapse.

    They must not collapse to one anchor.
    """
    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -1,4 +1,2 @@ resource "aws_kms_key" "a" {
-  prevent_destroy = true
-  deletion_protection = true
   description = "production data encryption key"
 }
"""
    out = check_lifecycle_protection_removal(diff)
    assert len(out) == 2, f"Expected 2 findings, got {len(out)}: {out}"
    assert out[0]["anchor_line"] != out[1]["anchor_line"], (
        "Forward-pending removals must anchor to distinct new-side lines "
        "to avoid canonical_key collision in the dedup ledger"
    )


def test_anchor_line_matches_parse_diff_numbering():
    from normalize_diff import diff_snippet, parse_diff

    diff = """diff --git a/infra/kms.tf b/infra/kms.tf
--- a/infra/kms.tf
+++ b/infra/kms.tf
@@ -38,7 +38,6 @@ resource "aws_kms_key" "public_data" {
   description = "public data CMK"
   lifecycle {
-    prevent_destroy = true
   }
 }
"""
    out = check_lifecycle_protection_removal(diff)
    payload = parse_diff(diff, "origin/main", 1)
    snippet = diff_snippet(
        payload, out[0]["file"], out[0]["anchor_line"], out[0]["anchor_line"]
    )
    assert isinstance(snippet, list) and len(snippet) > 0, (
        "anchor_line must be resolvable by diff_snippet "
        "(else controller drops the finding)"
    )
