#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
"""Check that every CloudWatch Logs `log-stream:*` resource also grants its bare log-group ARN.

From 2027-04-26, CloudWatch Logs authorizes logs:CreateLogGroup (and related actions) against the
log-group ARN itself (`...:log-group:<name>`), so a statement that only lists
`...:log-group:<name>:log-stream:*` stops working. This scans CloudFormation YAML line by line
(CFN short tags such as !Sub break yaml.safe_load) and reports every `log-stream:*` resource that has
no sibling bare-group resource in the same `Resource` list.

Usage: check_log_group_arns.py [root]   (default root: aws_sra_examples)
Exit 0 when clean, 1 when any offender is found (printed as file:line), 2 when no YAML was found to scan.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SUFFIX = ":log-stream:*"
SCALAR = re.compile(r"^\s*Resource:\s*!Sub\s+(\S+):log-stream:\*\s*$")
ITEM = re.compile(r"^(\s*)-\s*!Sub\s+(\S+)\s*$")


def list_block(lines: list[str], idx: int, indent: str) -> list[str]:
    """Return the !Sub values of the contiguous list items at `indent` around line `idx`."""
    values = []
    for step in (-1, 1):
        i = idx if step == 1 else idx - 1
        while 0 <= i < len(lines):
            m = ITEM.match(lines[i])
            if not m or m.group(1) != indent:
                break
            values.append(m.group(2))
            i += step
    return values


def check_file(path: Path) -> list[int]:
    lines = path.read_text(encoding="utf-8").splitlines()
    offenders = []
    for idx, line in enumerate(lines):
        if SUFFIX not in line:
            continue
        if SCALAR.match(line):
            offenders.append(idx + 1)
            continue
        m = ITEM.match(line)
        if m and m.group(2).endswith(SUFFIX):
            bare = m.group(2)[: -len(SUFFIX)]
            if bare not in list_block(lines, idx, m.group(1)):
                offenders.append(idx + 1)
            continue
        offenders.append(idx + 1)  # an unrecognised form: report it so nothing slips through
    return offenders


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else "aws_sra_examples")
    paths = sorted(root.rglob("*.yaml")) if root.is_dir() else []
    if not paths:
        print(f"no *.yaml files under {root!s} (run from the repo root or pass the templates directory)", file=sys.stderr)
        return 2
    found = 0
    for path in paths:
        for lineno in check_file(path):
            print(f"{path}:{lineno}")
            found += 1
    print(f"{found} log-stream:* resource(s) without a bare log-group ARN", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
