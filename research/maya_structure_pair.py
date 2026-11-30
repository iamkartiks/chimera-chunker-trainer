#!/usr/bin/env python3
"""Summarize two plain Maya ASCII saves without emitting scene content (Python 3.8+)."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re


TRIVIA = re.compile(rb"\s+|//[^\r\n]*|/\*.*?\*/", re.DOTALL)
SPECIAL = re.compile(rb'[";]|//|/\*')
EOL = re.compile(rb"[\r\n]")
WORD = re.compile(rb"[A-Za-z_][A-Za-z_0-9]*")
CURVE = re.compile(rb"createNode\s+animCurve[A-Z]+\b")
KEY_ATTR = re.compile(rb'setAttr\b[^";]*"\.(?:ktv|keyTimeValue)(?:\[|")')
KNOWN = {b"file", b"fileInfo", b"requires", b"currentUnit", b"createNode",
         b"setAttr", b"addAttr", b"connectAttr", b"disconnectAttr", b"select", b"rename"}


def command_end(data, start):
    pos = start
    while True:
        token = SPECIAL.search(data, pos)
        if token is None:
            raise ValueError("Unterminated command at byte {}".format(start))
        pos = token.end()
        if token[0] == b";":
            return pos
        if token[0] == b"//":
            newline = EOL.search(data, pos)
            pos = newline.end() if newline else len(data)
        elif token[0] == b"/*":
            close = data.find(b"*/", pos)
            if close < 0:
                raise ValueError("Unterminated block comment at byte {}".format(token.start()))
            pos = close + 2
        else:
            while True:
                quote = data.find(b'"', pos)
                if quote < 0:
                    raise ValueError("Unterminated string in command at byte {}".format(start))
                back = quote
                while back > pos and data[back - 1] == 92:
                    back -= 1
                pos = quote + 1
                if (quote - back) % 2 == 0:
                    break


def records(data):
    start = 3 if data.startswith(b"\xef\xbb\xbf") else 0
    if not data.startswith(b"//Maya ASCII", start):
        raise ValueError("Expected a plain .ma with a Maya ASCII header")
    if start:
        yield 0, start, "layout"
    while start < len(data):
        end = start
        trivia = TRIVIA.match(data, end)
        while trivia:
            end = trivia.end()
            trivia = TRIVIA.match(data, end)
        if end != start:
            category = "layout"
        else:
            end = command_end(data, start)
            word = WORD.match(data, start)
            name = word[0] if word else b""
            category = name.decode("ascii") if name in KNOWN else "other_command"
            if name == b"createNode" and CURVE.match(data, start, end):
                category = "createNode_animation_curve"
            elif name == b"setAttr" and KEY_ATTR.match(data, start, end):
                category = "setAttr_key_values"
        yield start, end, category
        start = end


def scan(path, visit):
    data = path.read_bytes()
    view = memoryview(data)
    groups = {}
    for start, end, category in records(data):
        digest = hashlib.sha256(view[start:end]).digest()
        size = end - start
        stats = groups.setdefault(category, Counter())
        stats["records"] += 1
        stats["bytes"] += size
        visit(start, digest, size, category, stats)
    return {"file_bytes": len(data), "by_category": groups}


def compare(base, target):
    offsets = {}
    first = {}
    repeated = set()

    def index(start, digest, size, category, stats):
        offsets[start] = digest
        if digest in first:
            repeated.add(digest)
        else:
            first[digest] = start

    base_report = scan(base, index)
    totals = Counter()
    shifts = Counter()

    def match(start, digest, size, category, stats):
        if offsets.get(start) == digest:
            kind = "same_offset_bytes"
        elif digest in first:
            kind = "other_offset_bytes"
            if digest not in repeated and category != "layout":
                shifts[start - first[digest]] += size
        else:
            kind = "no_exact_base_record_bytes"
        stats[kind] += size
        totals[kind] += size

    target_report = scan(target, match)
    return {"schema": "maya-structure-pair-v1", "base": base_report, "target": target_report,
            "target_overlap": {k: totals[k] for k in
                               ("same_offset_bytes", "other_offset_bytes", "no_exact_base_record_bytes")},
            "top_shifted_command_offsets": [
                {"target_minus_base_bytes": offset, "target_bytes": size}
                for offset, size in shifts.most_common(5)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    try:
        report = compare(args.base, args.target)
    except (OSError, ValueError) as exc:
        parser.exit(1, "{}\n".format(exc))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
