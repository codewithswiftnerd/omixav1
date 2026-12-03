"""Ask your data in plain English (Omixa Pro). Deterministic: the question is matched to columns and values, then
pandas counts. Every answer says exactly how it was worked out ("Counted rows where State is Lagos: 12 of 60"), so
it can be checked, and it can never be a made-up number. Questions it can't map are answered with examples it can.

Understood shapes (any wording close to these):
  how many <value> / how many from <value> / how many <value> and <value>
  what percentage (of <value>) are <value>
  average | median | highest | lowest | total <number column> (for/among <value>)
  most common <column> / <column> breakdown | by <column> | each <column>
  how many agreed with <rating-scale question>
"""
from __future__ import annotations

import re

import pandas as pd

from protools import describe as D

STOP = {"the", "a", "an", "of", "in", "on", "for", "to", "and", "or", "is", "are", "was", "were", "who", "what", "how",
        "many", "much", "do", "did", "does", "with", "by", "per", "each", "from", "that", "this", "my", "our", "their",
        "there", "people", "respondents", "students", "rows", "records", "number", "count", "percentage", "percent",
        "average", "mean", "median", "total", "sum", "most", "common", "highest", "lowest", "top", "show", "me",
        "give", "list", "which", "breakdown", "distribution", "among", "have", "has", "had", "be", "it", "they",
        "said", "say", "answered", "chose", "picked", "your", "you", "i", "we", "us", "all", "any", "their"}

AGREE_WORDS = {"agree", "agreed", "agrees", "agreeing"}
DISAGREE_WORDS = {"disagree", "disagreed", "disagrees"}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text).lower())


def _stem(t: str) -> str:
    for suf in ("ies", "es", "s"):
        if len(t) > 4 and t.endswith(suf):
            return t[: -len(suf)] + ("y" if suf == "ies" else "")
    return t


class Asker:
    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.vars = {v.name: v for v in D.describe(df)}
        self.n = len(df)
        self.who = D.respondent_word(df)
        # normalised display values per column (same title-casing as the tables)
        self.cols = {}
        for name, v in self.vars.items():
            s = df[name].map(lambda x: None if D._blank(x) else str(x).strip())
            if v.kind == "categorical":
                if all((x or "") == (x or "").lower() for x in s.dropna()):
                    s = s.map(lambda x: x.title() if isinstance(x, str) and not re.search(r"\d", x) else x)
            elif v.kind == "likert":
                s = s.map(lambda x: D.LIKERT_ALIASES.get(x.lower(), x.lower()).title() if isinstance(x, str) else x)
            self.cols[name] = s

    # ---------------------------------------------------------- matching
    def _column_mentions(self, q_tokens: set) -> list[str]:
        scored = []
        for name, v in self.vars.items():
            toks = {_stem(t) for t in _tokens(name) if t not in STOP and len(t) > 2}
            hit = len(toks & {_stem(t) for t in q_tokens})
            if hit:
                scored.append((hit / max(1, len(toks)), hit, name))
        scored.sort(reverse=True)
        return [n for _, _, n in scored]

    def _value_filters(self, q: str) -> list[tuple[str, set, str]]:
        """[(column, {values}, label)] for values written in the question, longest match first, one per column."""
        found, used_spans = [], []
        cands = []
        self._pos = {}
        for name, v in self.vars.items():
            if v.kind not in ("categorical", "likert"):
                continue
            for val in self.cols[name].dropna().unique():
                low = str(val).lower()
                if len(low) < 2:
                    continue
                for m in re.finditer(r"(?<![a-z0-9])" + re.escape(low) + r"(?![a-z0-9])", q):
                    cands.append((len(low), m.start(), m.end(), name, val))
        for ln, a, b, name, val in sorted(cands, key=lambda x: (-x[0], x[1])):
            if any(a < e and b > s for s, e in used_spans) or any(c == name for c, _, _ in found):
                continue
            used_spans.append((a, b))
            found.append((name, {val}, f"{name} is {val}"))
            self._pos[name] = a
        # "agreed with X" on a rating-scale question = Agree + Strongly Agree
        qt = set(_tokens(q))
        if qt & AGREE_WORDS or qt & DISAGREE_WORDS:
            want_dis = bool(qt & DISAGREE_WORDS)
            for name in self._column_mentions(qt):
                if self.vars[name].kind == "likert" and not any(c == name for c, _, _ in found):
                    vals = {s for s in self.vars[name].scale if ("disagree" in s.lower()) == want_dis and "agree" in s.lower()}
                    if vals:
                        found = [f for f in found if not (f[0] == name)]
                        found.append((name, vals, f"{name} is {' or '.join(sorted(vals))}"))
                        self._pos[name] = 10 ** 6
                    break
        return sorted(found, key=lambda f: self._pos.get(f[0], 0))

    def _mask(self, filters) -> pd.Series:
        m = pd.Series(True, index=self.df.index)
        for col, vals, _ in filters:
            m &= self.cols[col].isin(vals)
        return m

    # ---------------------------------------------------------- answering
    def answer(self, question: str) -> dict:
        q = " " + str(question or "").lower().strip() + " "
        qt = set(_tokens(q))
        if not qt:
            return self._help("Type a question about your data.")
        filters = self._value_filters(q)
        mentions = self._column_mentions(qt)
        numeric = [c for c in mentions if self.vars[c].kind == "numeric" or (self.vars[c].kind == "likert")]
        stat = next((k for k, words in (("mean", ("average", "mean")), ("median", ("median",)),
                                        ("max", ("highest", "maximum", "max", "oldest", "largest", "biggest", "most hours")),
                                        ("min", ("lowest", "minimum", "min", "youngest", "smallest", "least")),
                                        ("sum", ("total", "sum"))) if any(w in qt or f" {w} " in q for w in words)), None)
        group = any(w in qt for w in ("breakdown", "distribution", "each", "per")) or re.search(r"\bby [a-z]", q) or \
            ("most" in qt and "common" in qt) or "popular" in qt or "top" in qt

        # 1. a statistic of a number column
        if stat and numeric:
            col = numeric[0]
            sub = self._mask([f for f in filters if f[0] != col])
            vals = pd.to_numeric(self.df.loc[sub, col].map(D._num), errors="coerce").dropna() if self.vars[col].kind == "numeric" \
                else self.cols[col][sub].map(lambda x: self.vars[col].codes.get(x) if x else None).dropna().astype(float)
            if vals.empty:
                return self._help("There are no numbers to work with for that.")
            fn = {"mean": vals.mean, "median": vals.median, "max": vals.max, "min": vals.min, "sum": vals.sum}[stat]
            x = round(float(fn()), 2)
            x = int(x) if x == int(x) else x
            word = {"mean": "average", "median": "median", "max": "highest", "min": "lowest", "sum": "total"}[stat]
            scope = (" for " + " and ".join(" or ".join(sorted(map(str, v))) for c_, v, _ in filters if c_ != col) + f" {self.who}") \
                if [f for f in filters if f[0] != col] else ""
            extra = f" (on a 1 to {len(self.vars[col].scale)} scale)" if self.vars[col].kind == "likert" else ""
            return {"understood": True, "answer": f"The {word} {col} is {x}{extra}{scope}.",
                    "how": f"Took the {word} of {len(vals)} filled-in values in “{col}”{scope}.", "value": x}

        # 2. a percentage
        if any(w in qt for w in ("percentage", "percent", "proportion", "share")) or "%" in q:
            if not filters:
                return self._help("Say which answer you mean, for example “what percentage are female?”")
            of_at = q.find(" of ")
            if len(filters) > 1 and of_at != -1 and self._pos.get(filters[0][0], 0) > of_at:
                base_f, target = [filters[0]], filters[1:]
            else:
                base_f, target = filters[:-1], filters[-1:]
            base = self._mask(base_f)
            hit = base & self._mask(target)
            answered = base & self.cols[target[0][0]].notna()
            denom = int(answered.sum())
            if not denom:
                return self._help("Nobody in that group answered that question.")
            pct = round(100.0 * int(hit.sum()) / denom, 1)
            group_words = " and ".join(" or ".join(sorted(map(str, v))) for _, v, _ in base_f)
            target_words = " and ".join(" or ".join(sorted(map(str, v))) for _, v, _ in target)
            who = f"{group_words} {self.who}" if base_f else self.who
            return {"understood": True, "answer": f"{pct}% of {who} are {target_words} ({int(hit.sum())} of {denom}).",
                    "how": f"Counted rows where {' and '.join(l for _, _, l in target)}"
                           + (f" among rows where {' and '.join(l for _, _, l in base_f)}" if base_f else "")
                           + f": {int(hit.sum())} of the {denom} who answered.", "value": pct}

        # 3. a breakdown / most common
        if group and mentions:
            col = next((c for c in mentions if self.vars[c].kind in ("categorical", "likert")), None)
            if col:
                sub = self._mask([f for f in filters if f[0] != col])
                vc = self.cols[col][sub].dropna().value_counts()
                rows = [[str(k), int(c), round(100.0 * c / max(1, int(vc.sum())), 1)] for k, c in vc.items()]
                top = rows[0] if rows else None
                scope = (" among rows where " + " and ".join(l for _, _, l in filters if _ != col)) if [f for f in filters if f[0] != col] else ""
                return {"understood": True,
                        "answer": f"Most common {col}: {top[0]} ({top[1]}, {top[2]}%)." if top else f"No answers in {col}.",
                        "table": {"columns": [col, "Count", "Percent (%)"], "rows": rows[:15]},
                        "how": f"Counted each answer in “{col}”{scope}."}

        # 4. a count
        if filters or "how" in qt and "many" in qt or "count" in qt or "number" in qt:
            if not filters:
                return {"understood": True, "answer": f"There are {self.n} {self.who} in this file.",
                        "how": f"Counted all {self.n} rows.", "value": self.n}
            m = self._mask(filters)
            k = int(m.sum())
            cond = " and ".join(l for _, _, l in filters)
            words = " and ".join(f"{c}: {' or '.join(sorted(map(str, v)))}" for c, v, _ in filters)
            return {"understood": True, "answer": f"{k} of {self.n} {self.who} ({round(100.0 * k / self.n, 1) if self.n else 0}%) match {words}.",
                    "how": f"Counted rows where {cond}: {k} of {self.n}.", "value": k}
        return self._help("I couldn't match that to your columns.")

    def suggestions(self) -> list[str]:
        out = []
        cats = [v for v in self.vars.values() if v.kind == "categorical" and v.freq]
        nums = [v for v in self.vars.values() if v.kind == "numeric"]
        lik = [v for v in self.vars.values() if v.kind == "likert"]
        if cats:
            out.append(f"How many {self.who} are {cats[0].freq[0][0]}?")
        if cats:
            out.append(f"What percentage of {self.who} are {cats[0].freq[-1][0] if len(cats[0].freq) > 1 else cats[0].freq[0][0]}?")
        if nums:
            out.append(f"What is the average {nums[0].name}" + (f" for {cats[0].freq[0][0]}?" if cats else "?"))
        if lik:
            out.append(f"How many agreed that {lik[0].name.lower()}?")
        if len(cats) > 1:
            out.append(f"Breakdown by {cats[1].name}")
        return out[:5]

    def _help(self, msg: str) -> dict:
        return {"understood": False, "answer": msg, "suggestions": self.suggestions(),
                "how": "Omixa only answers what it can count exactly from your file."}
