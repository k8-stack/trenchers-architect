#!/usr/bin/env python3
"""Copy every '| PREFIX-NN | item | severity | evidence |' defect row from audits/ and review/ into open-items/OPEN_ITEMS.md (idempotent)."""
import re, pathlib
root = pathlib.Path(__file__).resolve().parent.parent
oi = root / "open-items/OPEN_ITEMS.md"
text = oi.read_text()
have = set(re.findall(r'^\| ([A-Z][A-Z0-9]{1,5}-\d+) \|', text, re.M))
rows = []
for f in sorted(list((root/"audits").glob("*.md")) + list((root/"review").glob("*.md")) + list((root/"benchmarks").glob("*.md")) + list((root/"design").glob("*.md"))):
    for line in f.read_text().splitlines():
        m = re.match(r'^\| *([A-Z][A-Z0-9]{1,5}-\d+) *\|(.*)\|\s*$', line)
        if not m or m.group(1) in have: continue
        cells = [c.strip() for c in m.group(2).split('|')]
        if len(cells) < 2: continue
        item, sev = cells[0], cells[1]
        rows.append(f"| {m.group(1)} | {f.name} | {item} | {sev} | OPEN |")
        have.add(m.group(1))
oi.write_text(text.rstrip('\n') + '\n' + '\n'.join(rows) + ('\n' if rows else ''))
print(f"added {len(rows)}")
