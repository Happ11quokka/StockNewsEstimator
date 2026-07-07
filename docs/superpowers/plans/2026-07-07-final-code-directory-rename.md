# Final Code Directory Rename Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rename the corrected final-code directory and document its executable workflow.

**Architecture:** Preserve every file through a Git-aware directory move, then update all textual references. The follow-up README becomes the canonical entry point for prerequisites, commands, outputs, and verification.

**Tech Stack:** Git, Markdown, Python, pytest

---

### Task 1: Rename the final-code directory

**Files:**
- Move: `followup_2025_lookahead_audit/codes_latest_이재혁/`
- To: `followup_2025_lookahead_audit/codes_latest_최종본/`

- [ ] Move the directory with Git.
- [ ] Confirm the old path is absent and the new path contains all files.

### Task 2: Update documentation

**Files:**
- Modify: `followup_2025_lookahead_audit/README.md`
- Modify: `docs/superpowers/specs/2026-07-06-filter-lookahead-3way-repro-design.md`

- [ ] Replace references to the old directory name.
- [ ] Add final-code prerequisites, path configuration, execution commands, outputs, and tests to the README.
- [ ] State that `1_filter_lookahead_orig.py` is comparison-only.

### Task 3: Verify and publish

- [ ] Search for stale `codes_latest_이재혁` references.
- [ ] Run final-code tests and Python compilation.
- [ ] Check the Git diff and commit the implementation.
- [ ] Push `main` and verify the remote commit.
