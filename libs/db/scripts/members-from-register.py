#!/usr/bin/env python3
"""
Turns the Sunday School register export (SpreadsheetML ".xls", sheet
"User Completeness") into SQL that upserts the members table.

    python3 libs/db/scripts/members-from-register.py export.xls \\
      [--skip-ids 795-868,901] [--regular-ids ids.txt]
    python3 libs/db/scripts/members-from-register.py --fake 25 > sample.sql

The output contains personal data: never print it and never write it into
the repos. Pipe it straight into psql inside the database container, e.g.

    python3 libs/db/scripts/members-from-register.py export.xls \\
      | ssh ops@server 'sudo docker exec -i felege-db-production \\
          psql -U felege -d felege -v ON_ERROR_STOP=1 -q'

Rules:
- members.id is the number at the end of the member ID, which has four or
  five digits (ssu/01/03/05/00042 -> 42, SSU/01/03/05/0719 -> 719).
  member_id is stored exactly as the register writes it
- re-running updates names, phone, email, type, gender and status, and never
  touches auth_user_id (existing account links stay)
- rows without a member ID are skipped and counted on stderr
- gender: Female -> ሴት, Male -> ወንድ (any case); ሴት and ወንድ stay; anything
  else is stored as NULL
- a grandfather name that is exactly "TBD" (any case) is stored as NULL
- --skip-ids A-B[,C-D,...] leaves out the rows whose number is in a range
  (single numbers work too); they are counted separately on stderr
- --regular-ids FILE: the file holds numbers separated by commas or
  newlines. These rows get the member type Regular whatever the register
  says. stderr counts the rows whose type was changed this way
- the SQL is one transaction. It stops, and nothing is changed, when an
  incoming id is already in members with a different member_id
- --fake N writes N made-up members (ids ssu/01/03/05/9xxxx) for staging

stderr gets counts only: members, skipped rows, member types, gender.

Standard library only (Python 3.8+).
"""
import argparse
import random
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter

NS = "{urn:schemas-microsoft-com:office:spreadsheet}"
ID_RE = re.compile(r"^ssu/\d{2}/\d{2}/\d{2}/(\d{4,5})$", re.IGNORECASE)
GENDERS = {"ወንድ", "ሴት"}
GENDER_NAMES = {"female": "ሴት", "male": "ወንድ"}
TYPES = {"Regular", "Regular_Youth", "Special_Regular", "Honorary"}
PLACEHOLDER = "tbd"
COLUMNS = ["Custom ID", "Full Name", "First Name", "Last Name", "Email",
           "Phone Number", "Member Type", "Gender", "Member Status"]
FIELDS = ("id, member_id, member_type_id, name, father_name, grandfather_name, "
          "gender, status, address_phone, address_email")


def read_rows(path):
    root = ET.parse(path).getroot()
    rows = []
    for r in root.iter(NS + "Row"):
        vals = []
        for c in r.findall(NS + "Cell"):
            idx = c.get(NS + "Index")
            if idx:
                while len(vals) < int(idx) - 1:
                    vals.append("")
            d = c.find(NS + "Data")
            vals.append((d.text or "").strip() if d is not None else "")
        rows.append(vals)
    if not rows:
        sys.exit("No rows found. Is this the register export?")
    header = rows[0]
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        sys.exit(f"Missing columns: {', '.join(missing)}")
    pos = {c: header.index(c) for c in COLUMNS}
    out = []
    for vals in rows[1:]:
        vals = vals + [""] * (len(header) - len(vals))
        out.append({c: vals[pos[c]] for c in COLUMNS})
    return out


def fake_rows(n):
    first = ["አበበ", "ሰላም", "ዮሐንስ", "ማርታ", "ሚካኤል", "ሄለን", "ዳዊት", "ቤተልሔም", "ናትናኤል", "ኤልሳቤጥ"]
    last = ["በቀለ", "ተስፋዬ", "ገብሩ", "ደስታ", "ኃይሉ", "ታደሰ", "አለሙ", "ወልዴ", "ሙሉጌታ", "ካሳ"]
    rnd = random.Random(42)
    rows = []
    for i in range(1, n + 1):
        f, l, g = rnd.choice(first), rnd.choice(last), rnd.choice(last)
        rows.append({
            "Custom ID": f"ssu/01/03/05/{90000 + i:05d}",
            "Full Name": f"{f} {l} {g}", "First Name": f, "Last Name": l,
            "Email": "", "Phone Number": f"+2519000{i:05d}",
            "Member Type": rnd.choice(sorted(TYPES - {"Honorary"})),
            "Gender": rnd.choice(sorted(GENDERS)), "Member Status": "Active",
        })
    return rows


def parse_ranges(text):
    """'795-868,901' -> [(795, 868), (901, 901)]"""
    ranges = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        if not m:
            sys.exit(f"--skip-ids: cannot read '{part}'. Use A-B or a single number.")
        low, high = int(m.group(1)), int(m.group(2) or m.group(1))
        if low > high:
            sys.exit(f"--skip-ids: '{part}' starts above its end.")
        ranges.append((low, high))
    if not ranges:
        sys.exit("--skip-ids: no ranges given.")
    return ranges


def read_ids(path):
    """Numbers separated by commas or newlines. Errors never show the content."""
    with open(path, encoding="utf-8-sig") as f:
        entries = [e for e in re.split(r"[,\s]+", f.read()) if e]
    if not entries:
        sys.exit("--regular-ids: the file holds no ids.")
    for i, e in enumerate(entries, 1):
        if not e.isdigit():
            sys.exit(f"--regular-ids: entry {i} of {len(entries)} is not a number.")
    return {int(e) for e in entries}


def lit(v):
    return "NULL" if v is None or v == "" else "'" + v.replace("'", "''") + "'"


def counts_line(label, counter):
    ordered = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return f"{label}: " + ", ".join(f"{k} {n}" for k, n in ordered)


def to_sql(rows, skip_ranges=(), regular_ids=frozenset()):
    values, skipped, skipped_by_range, overrides, seen = [], 0, 0, 0, {}
    types, genders = Counter(), Counter()
    for r in rows:
        mid = r["Custom ID"].strip()
        m = ID_RE.match(mid)
        if not m:
            skipped += 1
            continue
        num = int(m.group(1))
        if any(low <= num <= high for low, high in skip_ranges):
            skipped_by_range += 1
            continue
        if num in seen and seen[num] != mid.lower():
            sys.exit(f"Two member IDs map to id {num}: {seen[num]} and {mid}")
        if num in seen:
            skipped += 1
            continue
        seen[num] = mid.lower()
        first, last = r["First Name"].strip(), r["Last Name"].strip()
        words = r["Full Name"].split()
        grandfather = " ".join(words[2:]) if words[:2] == [first, last] and len(words) > 2 else None
        if grandfather and grandfather.lower() == PLACEHOLDER:
            grandfather = None
        if not first or not last:
            skipped += 1
            continue
        mtype = r["Member Type"].strip()
        if num in regular_ids:
            if mtype != "Regular":
                overrides += 1
            mtype = "Regular"
        if mtype not in TYPES:
            mtype = None
        type_sql = f"(SELECT id FROM member_types WHERE name = {lit(mtype)})" if mtype else "NULL"
        gender = r["Gender"].strip()
        gender = gender if gender in GENDERS else GENDER_NAMES.get(gender.lower())
        status = r["Member Status"].strip() or "Active"
        types[mtype or "none"] += 1
        genders[gender or "none"] += 1
        values.append(
            f"  ({num}, {lit(mid)}, {type_sql}, {lit(first)}, {lit(last)}, {lit(grandfather)}, "
            f"{lit(gender)}, {lit(status)}, {lit(r['Phone Number'].strip())}, {lit(r['Email'].strip())})"
        )
    if not values:
        sys.exit("No valid members found.")
    print(f"Members: {len(values)}, skipped: {skipped}, skipped by range: {skipped_by_range}, "
          f"type overrides: {overrides}", file=sys.stderr)
    print(counts_line("Types", types), file=sys.stderr)
    print(counts_line("Gender", genders), file=sys.stderr)
    return "\n".join([
        "-- Generated by libs/db/scripts/members-from-register.py. Contains personal data.",
        "BEGIN;",
        "CREATE TEMP TABLE register_import (",
        "  id bigint PRIMARY KEY, member_id text NOT NULL, member_type_id bigint,",
        "  name text, father_name text, grandfather_name text, gender text, status text,",
        "  address_phone text, address_email text",
        ") ON COMMIT DROP;",
        f"INSERT INTO register_import ({FIELDS}) VALUES",
        ",\n".join(values) + ";",
        # An id that is already used by another member ID would otherwise fail on
        # the primary key with the row in the message. Stop with the count only.
        "DO $$",
        "DECLARE clashes bigint;",
        "BEGIN",
        "  SELECT count(*) INTO clashes FROM register_import r",
        "    JOIN members m ON m.id = r.id WHERE m.member_id <> r.member_id;",
        "  IF clashes > 0 THEN",
        "    RAISE EXCEPTION 'Register import stopped: % incoming id(s) already exist in members"
        " with a different member_id. Nothing was changed.', clashes;",
        "  END IF;",
        "END $$;",
        f"INSERT INTO members ({FIELDS})",
        f"SELECT {FIELDS} FROM register_import ORDER BY id",
        "ON CONFLICT (member_id) DO UPDATE SET",
        "  member_type_id = EXCLUDED.member_type_id, name = EXCLUDED.name,",
        "  father_name = EXCLUDED.father_name, grandfather_name = EXCLUDED.grandfather_name,",
        "  gender = EXCLUDED.gender, status = EXCLUDED.status,",
        "  address_phone = EXCLUDED.address_phone, address_email = EXCLUDED.address_email,",
        "  updated_at = now();",
        "SELECT count(*) AS members_total, count(auth_user_id) AS members_linked FROM members;",
        "COMMIT;",
        "",
    ])


def main(argv):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("export", nargs="?", help="the register export (.xls)")
    parser.add_argument("--fake", type=int, metavar="N", help="write N made-up members instead")
    parser.add_argument("--skip-ids", metavar="A-B[,C-D,...]", help="leave these ids out")
    parser.add_argument("--regular-ids", metavar="FILE", help="ids that get the type Regular")
    args = parser.parse_args(argv[1:])
    if (args.export is None) == (args.fake is None):
        parser.error("give the register export or --fake N (one of the two)")
    rows = fake_rows(args.fake) if args.fake is not None else read_rows(args.export)
    skip_ranges = parse_ranges(args.skip_ids) if args.skip_ids is not None else ()
    regular_ids = read_ids(args.regular_ids) if args.regular_ids is not None else frozenset()
    sys.stdout.write(to_sql(rows, skip_ranges, regular_ids))


if __name__ == "__main__":
    main(sys.argv)
