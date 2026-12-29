#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pre-release guard for this PUBLIC repository.

Checks:
  1. No binary documents / images / archives (pptx, docx, pdf, png, jpg, zip ...)
     - those belong in private repositories only.
  2. No phone numbers / ID-card numbers / local user paths / personal e-mails
     / access tokens in tracked text files.
  3. Optional extra custom keywords via --terms "keyword1,keyword2" (useful for
     checking your local username or school name without hardcoding it here).

Run from the repository root:
    python scripts/check_public_release.py
    python scripts/check_public_release.py --terms "your_username,your_school"
Exit code 0 = clean, 1 = findings.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

BANNED_EXTS = {
    ".pptx", ".ppt", ".docx", ".doc", ".pdf", ".xlsx", ".xls", ".caj",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".zip", ".rar", ".7z",
}
TEXT_EXTS = {
    ".md", ".txt", ".py", ".json", ".yml", ".yaml", ".ps1", ".sh", ".bat",
    ".cmd", ".toml", ".cfg", ".ini", ".html", ".js", ".ts", ".css", ".xml", ".csv", ".tex",
}
PATTERNS = {
    "phone": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "student_id_like": re.compile(r"(?<!\d)20\d{8,10}(?!\d)"),
    "id_card_like": re.compile(
        r"(?<![0-9A-Za-z])[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])"
        r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![0-9A-Za-z])"
    ),
    "win_user_path": re.compile(r"(?i)[A-Z]:[\\/]+" r"Us" r"ers[\\/]+[^\s\\/<>:;]+"),
    "unix_user_path": re.compile(r"Us" r"ers/[^\s\\/:;]+"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "token_like": re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,}|gho_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,})"),
}
IGNORE_DIRS = {".git", "__pycache__"}


def tracked_files():
    try:
        out = subprocess.check_output(["git", "ls-files"], text=True)
        files = [l.strip() for l in out.splitlines() if l.strip()]
        if files:
            return files
    except Exception:
        pass
    return [str(p).replace("\\", "/") for p in Path(".").rglob("*") if p.is_file()]


def main():
    parser = argparse.ArgumentParser(description="Public repository hygiene guard")
    parser.add_argument("--terms", default="", help="Comma-separated extra sensitive keywords to reject")
    args = parser.parse_args()
    extra_terms = [t.strip() for t in args.terms.split(",") if t.strip()]

    root = Path.cwd()
    problems = []
    for rel in tracked_files():
        if any(part in IGNORE_DIRS for part in Path(rel).parts):
            continue
        p = root / rel
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext in BANNED_EXTS:
            problems.append(f"[binary] {rel}")
            continue
        if ext not in TEXT_EXTS and ext != "":
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception as exc:
            problems.append(f"[read-error] {rel}: {exc}")
            continue
        for kind, pat in PATTERNS.items():
            for m in pat.finditer(text):
                val = m.group(0)
                if kind == "email" and val.lower().endswith("users.noreply.github.com"):
                    continue
                line_no = text[:m.start()].count("\n") + 1
                problems.append(f"[{kind}] {rel}:{line_no}: {val}")
        low_text = text.lower()
        for term in extra_terms:
            pos = low_text.find(term.lower())
            while pos != -1:
                line_no = text[:pos].count("\n") + 1
                problems.append(f"[custom-term] {rel}:{line_no}: matched custom keyword #{extra_terms.index(term)+1}")
                pos = low_text.find(term.lower(), pos + len(term))

    if problems:
        print("PUBLIC RELEASE CHECK FAILED:\n")
        for item in problems:
            print(" -", item)
        return 1
    print("PUBLIC RELEASE CHECK OK: no binaries, no personal-data patterns.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
