"""A small, independent reader for uncompressed SPSS .sav files, used only by the tests to check the writer."""
import struct


def read_sav(data: bytes) -> dict:
    p = 0

    def take(n):
        nonlocal p
        b = data[p:p + n]
        assert len(b) == n, "file ends early"
        p += n
        return b

    def i32():
        return struct.unpack("<i", take(4))[0]

    def f64():
        return struct.unpack("<d", take(8))[0]

    assert take(4) == b"$FL2"
    take(60)
    assert i32() == 2
    case_size = i32()
    assert i32() == 0          # uncompressed
    i32()
    ncases = i32()
    assert f64() == 100.0
    take(9 + 8)
    label = take(64).rstrip(b" ").decode()
    take(3)
    segs, value_labels, ext = [], [], {}
    while True:
        rt = i32()
        if rt == 2:
            typ, has_label, nmiss, pfmt, wfmt = i32(), i32(), i32(), i32(), i32()
            name = take(8).decode().strip()
            vlabel = None
            if has_label:
                n = i32()
                vlabel = take(n).decode()
                take(-n % 4)
            take(8 * abs(nmiss))
            segs.append({"type": typ, "name": name, "label": vlabel, "fmt": pfmt})
        elif rt == 3:
            labels = {}
            for _ in range(i32()):
                v = f64()
                n = take(1)[0]
                labels[v] = take(n).decode()
                take(-(n + 1) % 8)
            assert i32() == 4
            idx = [i32() for _ in range(i32())]
            value_labels.append((idx, labels))
        elif rt == 7:
            sub, size, count = i32(), i32(), i32()
            ext[sub] = take(size * count)
        elif rt == 999:
            assert i32() == 0
            break
        else:
            raise AssertionError(f"unexpected record {rt}")
    assert case_size == len(segs), "case size must equal the number of variable records"
    assert struct.unpack("<8i", ext[3])[6] == 2 and struct.unpack("<8i", ext[3])[7] == 65001
    assert ext[20] == b"UTF-8"
    longs = dict(kv.split("=", 1) for kv in ext[13].decode().split("\t"))
    vars_, i = [], 0
    while i < len(segs):
        s = segs[i]
        assert s["type"] >= 0, "continuation record where a variable should start"
        n = 1 if s["type"] == 0 else (s["type"] + 7) // 8
        for c in segs[i + 1:i + n]:
            assert c["type"] == -1
        vars_.append({"name": longs.get(s["name"], s["name"]), "short": s["name"], "label": s["label"], "width": s["type"],
                      "segments": n, "first": i + 1, "fmt_type": s["fmt"] >> 16, "labels": {}})
        i += n
    by_index = {v["first"]: v for v in vars_}
    for idx, labels in value_labels:
        for k in idx:
            by_index[k]["labels"] = labels
    disp = struct.unpack(f"<{len(ext[11]) // 4}i", ext[11])
    assert len(disp) == 3 * len(vars_)
    for k, v in enumerate(vars_):
        v["measure"] = disp[3 * k]
    rows = []
    for _ in range(ncases):
        row = {}
        for v in vars_:
            if v["width"] == 0:
                x = f64()
                row[v["name"]] = None if x == -1.7976931348623157e+308 else x
            else:
                row[v["name"]] = take(8 * v["segments"])[:v["width"]].decode().rstrip(" ")
        rows.append(row)
    assert p == len(data), "extra bytes after the data"
    return {"label": label, "variables": vars_, "rows": rows}
