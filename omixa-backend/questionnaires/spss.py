"""SPSS .sav export, written directly (no SPSS or extra library needed).

The file follows the documented SPSS system-file layout (uncompressed, little-endian, UTF-8):
header record, one variable record per 8-byte segment, value-label records, extension records
(machine info, display parameters, long variable names, encoding), the dictionary terminator, then the data.

What researchers get when they open it:
  * one variable per question, named with the questionnaire's column names (Q1, Q2... or their own)
  * variable labels = the question text; value labels on every coded answer (1 = Lagos, 2 = Rivers...)
  * checkboxes split into 0/1 variables (Q4_1, Q4_2...), Likert grids into one variable per statement,
    ranking into one position variable per option; "Other" answers in a text variable next to the code
  * measurement levels set (nominal / ordinal / scale); dates and times as real SPSS date values
  * unanswered or skipped (hidden by logic) = system-missing
Text answers longer than 255 characters are cut to 255 (SPSS short strings).
"""
from __future__ import annotations

import re
import struct
import sys
import time
from datetime import date, datetime, timezone

from questionnaires import model

SYSMIS = -sys.float_info.max
HIGHEST = sys.float_info.max
LOWEST = -1.7976931348623155e+308          # the next representable value above -DBL_MAX
SPSS_EPOCH_OFFSET = 12219379200            # seconds between 1582-10-14 (SPSS day zero) and 1970-01-01
FMT_A, FMT_F, FMT_DATE, FMT_TIME, FMT_DATETIME = 1, 5, 20, 21, 22
NOMINAL, ORDINAL, SCALE = 1, 2, 3
OTHER_CODE_MIN = 99
MAX_STR = 255
DEVICE = {"phone": 1, "tablet": 2, "computer": 3}


class Var:
    def __init__(self, name, label, *, width=0, fmt=(FMT_F, 8, 0), measure=NOMINAL, labels=None, value=None,
                 row_number=False):
        self.name, self.label, self.width, self.fmt = name, label, width, fmt
        self.measure, self.labels, self.value = measure, labels or {}, value   # value(row) -> float|str|None
        self.row_number = row_number
        self.short = ""

    @property
    def segments(self):
        return 1 if self.width == 0 else (self.width + 7) // 8


def _cut(text: str, limit: int) -> bytes:
    b = (text or "").encode("utf-8")
    if len(b) <= limit:
        return b
    b = b[:limit]
    while b and (b[-1] & 0xC0) == 0x80:      # never split a UTF-8 character
        b = b[:-1]
    if b and b[-1] >= 0xC0:
        b = b[:-1]
    return b


class _Names:
    """Unique long names (case-insensitive, <=64) and unique 8-character short names."""
    def __init__(self):
        self.long, self.short = set(), set()

    def take(self, wanted: str) -> tuple[str, str]:
        base = re.sub(r"[^A-Za-z0-9_]", "_", wanted) or "V"
        if not base[0].isalpha():
            base = "V" + base
        base = base[:60]
        name, n = base, 1
        while name.upper() in self.long or name.upper() in model.SPSS_RESERVED:
            n += 1
            name = f"{base}_{n}"
        self.long.add(name.upper())
        short = name.upper()[:8]
        n = 1
        while short in self.short:
            n += 1
            tail = str(n)
            short = name.upper()[:8 - len(tail)] + tail
        self.short.add(short)
        return name, short


def _date_value(v):
    try:
        d = date.fromisoformat(v)
    except (TypeError, ValueError):
        return None
    return float((d - date(1970, 1, 1)).days * 86400 + SPSS_EPOCH_OFFSET)


def _time_value(v):
    try:
        t = datetime.strptime(v, "%H:%M")
    except (TypeError, ValueError):
        return None
    return float(t.hour * 3600 + t.minute * 60)


def build_variables(doc: dict) -> list[Var]:
    vs = [
        Var("Response", "Response number", fmt=(FMT_F, 8, 0), measure=SCALE, row_number=True),
        Var("Submitted", "Date and time the response was sent (UTC)", fmt=(FMT_DATETIME, 20, 0), measure=SCALE,
            value=lambda r: (r.get("submitted_at") or 0) + SPSS_EPOCH_OFFSET if r.get("submitted_at") else None),
        Var("Duration", "Time taken to answer (seconds)", fmt=(FMT_F, 8, 0), measure=SCALE, value=lambda r: r.get("duration_s")),
        Var("Device", "Device used", fmt=(FMT_F, 1, 0), labels={1: "Phone", 2: "Tablet", 3: "Computer"},
            value=lambda r: DEVICE.get(r.get("device"))),
    ]
    for q in doc["questions"]:
        t = q["type"]
        if t in model.NO_ANSWER:
            continue
        qid, var, title = q["id"], q["var"], q["title"] or q["var"]
        get = (lambda qid: lambda r: (r.get("answers") or {}).get(qid))(qid)
        opts = q.get("options") or []
        codes = {o["id"]: o["code"] for o in opts}
        vlabels = {o["code"]: o["label"] for o in opts}
        if t in ("single_choice", "dropdown"):
            other = max([OTHER_CODE_MIN] + [c + 1 for c in codes.values()]) if q.get("other") else None
            labels = dict(vlabels)
            if other:
                labels[other] = "Other"

            def single(r, get=get, codes=codes, other=other):
                v = get(r)
                if isinstance(v, dict):
                    return other
                return codes.get(v)
            vs.append(Var(var, title, labels=labels, value=single))
            if q.get("other"):
                vs.append(Var(f"{var}_other", f"{title} (other, typed)", width=MAX_STR,
                              value=lambda r, get=get: (get(r) or {}).get("other") if isinstance(get(r), dict) else None))
        elif t == "multi_choice":
            for o in opts:
                vs.append(Var(f"{var}_{o['code']}", f"{title}: {o['label']}", labels={0: "Not selected", 1: "Selected"},
                              value=lambda r, get=get, oid=o["id"]: None if get(r) is None else (1 if oid in (get(r).get("selected") or []) else 0)))
            if q.get("other"):
                vs.append(Var(f"{var}_other", f"{title}: Other (typed)", width=MAX_STR,
                              value=lambda r, get=get: (get(r) or {}).get("other") or None))
        elif t == "yes_no":
            vs.append(Var(var, title, labels={1: "Yes", 0: "No"},
                          value=lambda r, get=get: {"yes": 1, "no": 0}.get(get(r))))
        elif t in ("linear_scale", "rating"):
            labels = {}
            if t == "linear_scale":
                if q.get("min_label"):
                    labels[q["min"]] = q["min_label"]
                if q.get("max_label"):
                    labels[q["max"]] = q["max_label"]
            vs.append(Var(var, title, fmt=(FMT_F, 2, 0), measure=ORDINAL, labels=labels, value=get))
        elif t == "number":
            vs.append(Var(var, title, fmt=(FMT_F, 12, 0 if q.get("integer") else 2), measure=SCALE, value=get))
        elif t == "likert":
            for i, row in enumerate(q.get("rows") or [], 1):
                vs.append(Var(f"{var}_{i}", f"{title}: {row['label']}", measure=ORDINAL, labels=vlabels,
                              value=lambda r, get=get, rid=row["id"], codes=codes: codes.get((get(r) or {}).get(rid))))
        elif t == "ranking":
            for o in opts:
                vs.append(Var(f"{var}_{o['code']}", f"{title}: {o['label']} (position)", fmt=(FMT_F, 2, 0), measure=ORDINAL,
                              value=lambda r, get=get, oid=o["id"]: (get(r).index(oid) + 1) if isinstance(get(r), list) and oid in get(r) else None))
        elif t == "date":
            vs.append(Var(var, title, fmt=(FMT_DATE, 11, 0), measure=SCALE, value=lambda r, get=get: _date_value(get(r))))
        elif t == "time":
            vs.append(Var(var, title, fmt=(FMT_TIME, 5, 0), measure=SCALE, value=lambda r, get=get: _time_value(get(r))))
        else:   # short_text, long_text, email, phone
            vs.append(Var(var, title, width=MAX_STR, value=lambda r, get=get: get(r)))
    return vs


def _fit_string_widths(vs: list[Var], responses: list[dict]):
    for v in vs:
        if v.width:
            longest = max((len(_cut("" if v.value(r) is None else str(v.value(r)), MAX_STR)) for r in responses), default=0)
            v.width = max(8, longest)
            v.fmt = (FMT_A, v.width, 0)


def _fmt(code, width, dec):
    return (code << 16) | (min(width, 255) << 8) | dec


def write_sav(doc: dict, responses: list[dict]) -> bytes:
    return write_variables(doc.get("title") or "", build_variables(doc), responses)


def write_variables(title: str, vs: list[Var], responses: list) -> bytes:
    """Writes any list of Var over any rows (each Var's value() reads one row). Shared by Forms and Data."""
    _fit_string_widths(vs, responses)
    names = _Names()
    for v in vs:
        v.name, v.short = names.take(v.name)
    out = bytearray()
    i32 = lambda n: struct.pack("<i", n)
    f64 = lambda x: struct.pack("<d", x)
    case_size = sum(v.segments for v in vs)
    now = time.gmtime()

    # header record (176 bytes)
    out += b"$FL2"
    out += b"@(#) SPSS DATA FILE - Omixa questionnaires".ljust(60)
    out += i32(2) + i32(case_size) + i32(0) + i32(0) + i32(len(responses)) + f64(100.0)
    out += time.strftime("%d %b %y", now).encode().ljust(9)
    out += time.strftime("%H:%M:%S", now).encode().ljust(8)
    out += _cut(title, 64).ljust(64)
    out += b"\0\0\0"

    # variable records
    index_of = {}
    pos = 1
    for v in vs:
        index_of[id(v)] = pos
        label = _cut(v.label, 255)
        fmt = _fmt(*v.fmt)
        out += i32(2) + i32(v.width) + i32(1 if label else 0) + i32(0) + i32(fmt) + i32(fmt)
        out += v.short.encode().ljust(8)
        if label:
            out += i32(len(label)) + label + b" " * (-len(label) % 4)
        for _ in range(v.segments - 1):         # continuation records for strings wider than 8
            out += i32(2) + i32(-1) + i32(0) + i32(0) + i32(0) + i32(0) + b" " * 8
        pos += v.segments

    # value labels (numeric variables only), one record pair per variable
    for v in vs:
        if not v.labels or v.width:
            continue
        out += i32(3) + i32(len(v.labels))
        for value, text in sorted(v.labels.items()):
            lab = _cut(str(text), 120)
            out += f64(float(value)) + bytes([len(lab)]) + lab + b" " * (-(len(lab) + 1) % 8)
        out += i32(4) + i32(1) + i32(index_of[id(v)])

    # machine integer info (subtype 3) and floating point info (subtype 4)
    out += i32(7) + i32(3) + i32(4) + i32(8)
    out += i32(20) + i32(0) + i32(0) + i32(-1) + i32(1) + i32(1) + i32(2) + i32(65001)
    out += i32(7) + i32(4) + i32(8) + i32(3) + f64(SYSMIS) + f64(HIGHEST) + f64(LOWEST)
    # variable display parameters (subtype 11): measure, display width, alignment per variable
    out += i32(7) + i32(11) + i32(4) + i32(3 * len(vs))
    for v in vs:
        out += i32(v.measure) + i32(min(v.width, 40) if v.width else max(8, v.fmt[1])) + i32(0 if v.width else 1)
    # long variable names (subtype 13)
    long_names = "\t".join(f"{v.short}={v.name}" for v in vs).encode()
    out += i32(7) + i32(13) + i32(1) + i32(len(long_names)) + long_names
    # character encoding (subtype 20)
    out += i32(7) + i32(20) + i32(1) + i32(5) + b"UTF-8"
    # dictionary terminator
    out += i32(999) + i32(0)

    # data
    for n, r in enumerate(responses, 1):
        for v in vs:
            val = n if v.row_number else v.value(r)
            if v.width:
                raw = _cut("" if val is None else str(val), v.width)
                out += raw.ljust(v.segments * 8)
            else:
                bad = val is None or isinstance(val, str) or val != val      # None, text or NaN = system-missing
                out += f64(SYSMIS if bad else float(val))
    return bytes(out)
