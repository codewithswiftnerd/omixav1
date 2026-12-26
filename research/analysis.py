"""Automated statistical tools for research projects, each with a plain-English reading of the result.

These are automated: they choose the usual test for the data shape, report the numbers a supervisor expects
(statistic, degrees of freedom, p-value, effect size) and say what the result does and doesn't show. They never
claim more than the test supports, and every result says it should be checked with a supervisor.

Tools:
  frequencies(df, col)                    counts and percentages (Free)
  describe(df, col)                       count, missing, mean, SD, median, lowest and highest of a number column (Free)
  crosstab(df, row, col)                  table + chi-square test of independence, Cramer's V (Free)
  compare_groups(df, value, group)        2 groups: independent t-test (Welch) + Mann-Whitney U;
                                          3+ groups: one-way ANOVA + Kruskal-Wallis (Pro)
  correlation(df, x, y)                   Pearson r and Spearman rho (Pro)
  paired(df, before, after)               paired t-test + Wilcoxon signed-rank (Pro)
  reliability(df, items)                  Cronbach's alpha, with alpha if each item is dropped (Pro)
  linear(df, outcome, predictors)         multiple linear regression, least squares (Pro)
  logistic(df, outcome, predictors)       binary logistic regression, maximum likelihood (Pro)

Every result also carries:
  checks   [{"ok": True | False | None, "text"}]  the test's assumptions, looked at in this data
  chart    numbers for one picture (research/charts.py), or None
  use      which of the numbers fits this data better, when there are two to choose from
"""
from __future__ import annotations

import math
from contextvars import ContextVar

import pandas as pd

from protools.describe import describe_column

ALPHA = 0.05
NOTE = "Automated result. Check the choice of test and the reading with your supervisor before you report it."
FREE_TOOLS = {"frequencies", "describe", "crosstab"}
_PEOPLE = ContextVar("people", default=False)            # rows are people only when an Omixa questionnaire collected them


def _who(n=2) -> str:
    return ("person" if n == 1 else "people") if _PEOPLE.get() else ("record" if n == 1 else "records")


def _all_(verb_people: str, records: str) -> str:
    return verb_people if _PEOPLE.get() else records


class AnalysisError(Exception):
    pass


def _r(x, n=3):
    try:
        return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n) + 0.0      # + 0.0 turns -0.0 into 0.0
    except (TypeError, ValueError):
        return None


def _p_text(p) -> str:
    return "p < .001" if p is not None and p < 0.001 else f"p = {p:.3f}".replace("0.", ".") if p is not None else "p = n/a"


def variables(df: pd.DataFrame) -> list[dict]:
    out = []
    for c in df.columns:
        v = describe_column(c, df[c])
        out.append({"name": str(c), "kind": v.kind, "valid": v.valid, "missing": v.missing, "distinct": v.distinct})
    return out


def _col(df, name):
    if name not in df.columns:
        raise AnalysisError(f"There's no column called “{name}”.")
    return df[name]


def _numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.astype(str).str.replace(",", "", regex=False).str.strip(), errors="coerce")


def _cats(series: pd.Series) -> pd.Series:
    s = series.astype(object).where(series.notna(), None)
    s = s.map(lambda v: None if v is None or str(v).strip() == "" else str(v).strip())
    return s


def _chk(ok, text) -> dict:
    return {"ok": None if ok is None else bool(ok), "text": text}


def _normal(s, what) -> dict:
    """Shapiro-Wilk, read with the sample size in mind: tiny samples can't fail it and big ones nearly always do."""
    from scipy import stats
    s = pd.Series(s, dtype=float)
    if len(s) < 3 or s.nunique() < 2:
        return _chk(None, f"{what}: too few different values to check the shape.")
    if len(s) > 5000:
        s = s.sample(5000, random_state=1)
    w, p = stats.shapiro(s)
    skew = float(stats.skew(s))
    if p >= ALPHA:
        return _chk(True, f"{what}: close enough to a normal shape (Shapiro-Wilk W = {w:.2f}, {_p_text(p)}).")
    if len(s) >= 30 and abs(skew) < 1:
        return _chk(True, f"{what}: not perfectly normal (Shapiro-Wilk {_p_text(p)}), but with {len(s):,} {_who()} and little skew the test copes.")
    return _chk(False, f"{what}: not a normal shape (Shapiro-Wilk W = {w:.2f}, {_p_text(p)}, skew {skew:.1f}).")


def _box(name, s) -> dict:
    q1, m, q3 = (float(s.quantile(q)) for q in (.25, .5, .75))
    lo, hi = s[s >= q1 - 1.5 * (q3 - q1)].min(), s[s <= q3 + 1.5 * (q3 - q1)].max()
    out = s[(s < lo) | (s > hi)]
    return {"label": str(name)[:40], "lo": _r(lo), "q1": _r(q1), "median": _r(m), "q3": _r(q3), "hi": _r(hi), "mean": _r(s.mean()), "out": [_r(x) for x in out.head(30)]}


def frequencies(df, col) -> dict:
    s = _cats(_col(df, col)).dropna()
    if s.empty:
        raise AnalysisError("That column has no answers to count.")
    vc = s.value_counts()
    total = int(vc.sum())
    rows = [[str(k), int(v), _r(100.0 * v / total, 1)] for k, v in vc.items()]
    top = rows[0]
    return {"tool": "frequencies", "title": f"Frequencies: {col}", "columns": ["Answer", "Count", "Percent"], "rows": rows,
            "n": total, "missing": int(len(df) - total),
            "reading": f"{total} {_all_('people answered', _who(total))}. The most common answer was “{top[0]}” ({top[1]}, {top[2]}%)."
                       + (f" {len(df) - total} {_all_('left it blank', 'more had no value')}." if len(df) - total else ""),
            "chart": {"type": "bar", "x": f"Number of {_who()}", "bars": [[x[0][:40], x[1]] for x in rows[:12]]} if 2 <= len(rows) <= 25 else None, "checks": [], "warnings": [], "note": NOTE}


def _num_text(x, places=3) -> str:
    """2015, 45.2, 1,234,567: no comma in anything that could be a year."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    x = float(x)
    if x and abs(x) < .01:
        return f"{x:.3g}"
    t = f"{x:,.{places}f}" if abs(x) >= 10000 else f"{x:.{places}f}"
    return t.rstrip("0").rstrip(".") if places == 3 else t


def describe(df, col) -> dict:
    from protools.describe import _blank
    raw = _col(df, col)
    blank = raw.map(_blank).astype(bool)
    s = _numeric(raw)[~blank]
    odd, s = int(s.isna().sum()), s.dropna()
    if s.empty:
        raise AnalysisError(f"“{col}” has no numbers to describe.")
    gone, sd = int(blank.sum()), s.std(ddof=1) if len(s) > 1 else None
    lo, hi, mid = _num_text(s.min()), _num_text(s.max()), _num_text(s.median())
    return {"tool": "describe", "title": f"Summary: {col}", "columns": ["Measure", "Value"],
            "rows": [["Count", len(s)], ["Missing", gone], ["Mean", _num_text(s.mean(), 2)], ["Standard deviation", _num_text(sd, 2)], ["Median", mid], ["Lowest", lo], ["Highest", hi]],
            "n": len(s), "missing": gone, "test": {"name": "Descriptive statistics", "n": len(s)},
            "reading": f"{len(s)} {_who(len(s))}. The mean of “{col}” was {_num_text(s.mean(), 2)}" + (f" (SD = {_num_text(sd, 2)})" if sd is not None else "") + f" and the median was {mid}. Values ran from {lo} to {hi}."
                       + (f" {gone} more had no value." if gone else ""),
            "chart": None, "checks": [], "warnings": [f"{odd} value{'s' if odd != 1 else ''} in this column {'aren’t numbers and were' if odd != 1 else 'isn’t a number and was'} left out."] if odd else [], "note": NOTE}


def crosstab(df, row, col) -> dict:
    from scipy import stats
    a, b = _cats(_col(df, row)), _cats(_col(df, col))
    keep = a.notna() & b.notna()
    if keep.sum() < 5:
        raise AnalysisError(_all_("Too few people answered both questions to compare them.", "Too few records have both values to compare them."))
    t = pd.crosstab(a[keep], b[keep])
    if t.shape[0] < 2 or t.shape[1] < 2:
        raise AnalysisError("Each column needs at least two different answers to compare.")
    if t.shape[0] > 20 or t.shape[1] > 20:
        raise AnalysisError("One of these columns has too many different answers for a cross-tab. Group them first.")
    chi2, p, dof, expected = stats.chi2_contingency(t.values)
    n = int(t.values.sum())
    k = min(t.shape) - 1
    v = math.sqrt(chi2 / (n * k)) if n and k else None
    small = float((expected < 5).sum()) / expected.size
    strength = "very weak" if v is None or v < 0.1 else "weak" if v < 0.3 else "moderate" if v < 0.5 else "strong"
    sig = p < ALPHA
    reading = (f"χ²({dof}, N = {n}) = {chi2:.2f}, {_p_text(p)}, Cramér’s V = {v:.2f}. "
               + (f"Answers to “{row}” and “{col}” are related ({strength} association): the pattern is unlikely to be chance alone."
                  if sig else f"There’s no clear evidence that “{row}” and “{col}” are related in this sample.")
               + " This shows association, not cause.")
    warn = []
    if small > 0.2:
        warn.append(f"{round(small * 100)}% of cells expect fewer than 5 {_who()}, so chi-square may not be reliable. "
                    "Combine small groups, or ask your supervisor about Fisher’s exact test.")
    checks = [_chk(small <= 0.2 and expected.min() >= 1, f"{round(small * 100)}% of cells expect fewer than 5 {_who()} (up to 20% is acceptable), and the smallest expects {expected.min():.1f}."),
              _chk(None, f"Each {_who(1)} should be counted once. Omixa can’t see that from the file, so make sure {_all_('nobody answered', 'none appears')} twice.")]
    use = None
    if t.shape == (2, 2):
        _, pf = stats.fisher_exact(t.values)
        reading += f" Fisher’s exact test: {_p_text(pf)}."
        use = "Some cells are small, so report Fisher’s exact test." if small > 0 else None
    pct = t.div(t.sum(axis=1), axis=0) * 100
    chart = {"type": "stacked", "x": f"% within {row}"[:80], "rows": [str(i)[:40] for i in t.index], "parts": [[str(c)[:40], [_r(x, 1) for x in pct[c]]] for c in t.columns]} if t.shape[0] <= 10 and t.shape[1] <= 8 else None
    cols = [str(c) for c in t.columns]
    rows = [[str(idx)] + [int(x) for x in t.loc[idx].tolist()] + [int(t.loc[idx].sum())] for idx in t.index]
    rows.append(["Total"] + [int(x) for x in t.sum(axis=0).tolist()] + [n])
    return {"tool": "crosstab", "title": f"{row} by {col}", "columns": [row] + cols + ["Total"], "rows": rows,
            "test": {"name": "Chi-square test of independence", "chi2": _r(chi2), "df": int(dof), "p": _r(p, 4),
                     "cramers_v": _r(v), "n": n, **({"fisher_p": _r(pf, 4)} if t.shape == (2, 2) else {})}, "reading": reading, "warnings": warn, "checks": checks, "use": use, "chart": chart, "note": NOTE}


def compare_groups(df, value, group) -> dict:
    from scipy import stats
    y, g = _numeric(_col(df, value)), _cats(_col(df, group))
    keep = y.notna() & g.notna()
    y, g = y[keep], g[keep]
    groups = [(str(k), y[g == k]) for k in sorted(g.unique(), key=str)]
    groups = [(k, s) for k, s in groups if len(s) >= 2]
    if len(groups) < 2:
        raise AnalysisError(f"“{value}” needs numbers, and “{group}” needs at least two groups with 2+ {_who()} each.")
    if len(groups) > 12:
        raise AnalysisError("Too many groups to compare. Pick a column with fewer answers.")
    rows = [[k, len(s), _r(s.mean(), 2), _r(s.std(ddof=1), 2), _r(s.median(), 2)] for k, s in groups]
    n = int(sum(len(s) for _, s in groups))
    if all(s.nunique() < 2 for _, s in groups):
        raise AnalysisError(f"{_all_('Everyone', 'Every record')} in each group has the same “{value}”, so there's nothing to test.")
    checks = [_normal(s, f"“{k}”") for k, s in groups]
    lev = float(stats.levene(*[s for _, s in groups], center="median").pvalue)
    even = not (lev < ALPHA)
    checks.append(_chk(even, f"Spread is {'similar' if even else 'different'} between the groups (Levene {_p_text(lev)})." + ("" if len(groups) > 2 or even else " Welch’s t-test already allows for that.")))
    if len(groups) == 2 and not even:
        checks[-1]["ok"] = True
    bent = any(c["ok"] is False for c in checks[:len(groups)])
    extra = None
    if len(groups) == 2:
        (k1, s1), (k2, s2) = groups
        t, p = stats.ttest_ind(s1, s2, equal_var=False)
        u, pu = stats.mannwhitneyu(s1, s2, alternative="two-sided")
        sp = math.sqrt(((len(s1) - 1) * s1.var(ddof=1) + (len(s2) - 1) * s2.var(ddof=1)) / (len(s1) + len(s2) - 2)) if len(s1) + len(s2) > 2 else 0
        d = (s1.mean() - s2.mean()) / sp if sp else None
        size = "negligible" if d is None or abs(d) < 0.2 else "small" if abs(d) < 0.5 else "medium" if abs(d) < 0.8 else "large"
        hi, lo = (k1, k2) if s1.mean() > s2.mean() else (k2, k1)
        reading = (f"Welch’s t-test: t = {t:.2f}, {_p_text(p)}, Cohen’s d = {d:.2f} ({size}). "
                   + (f"“{hi}” scored higher on “{value}” than “{lo}”, and the difference is unlikely to be chance."
                      if p < ALPHA else f"The difference in “{value}” between “{k1}” and “{k2}” could be chance."))
        test = {"name": "Independent-samples t-test (Welch)", "t": _r(t), "p": _r(p, 4), "cohens_d": _r(d),
                "alternative": {"name": "Mann-Whitney U", "u": _r(u, 1), "p": _r(pu, 4)}, "n": n}
        alt = f"Mann-Whitney U (no normality assumption): U = {u:.1f}, {_p_text(pu)}."
    else:
        f, p = stats.f_oneway(*[s for _, s in groups])
        h, ph = stats.kruskal(*[s for _, s in groups])
        grand = y.mean()
        ss_b = sum(len(s) * (s.mean() - grand) ** 2 for _, s in groups)
        ss_t = float(((y - grand) ** 2).sum())
        eta = ss_b / ss_t if ss_t else None
        dfb, dfw = len(groups) - 1, n - len(groups)
        reading = (f"One-way ANOVA: F({dfb}, {dfw}) = {f:.2f}, {_p_text(p)}, η² = {eta:.2f}. "
                   + (f"At least one group differs on “{value}”. ANOVA doesn’t say which: a post-hoc test (for example Tukey) is the next step."
                      if p < ALPHA else f"The groups don’t clearly differ on “{value}”."))
        test = {"name": "One-way ANOVA", "f": _r(f), "df": [dfb, dfw], "p": _r(p, 4), "eta_squared": _r(eta),
                "alternative": {"name": "Kruskal-Wallis H", "h": _r(h), "p": _r(ph, 4)}, "n": n}
        alt = f"Kruskal-Wallis (no normality assumption): H = {h:.2f}, {_p_text(ph)}."
        if p < ALPHA:
            tk = stats.tukey_hsd(*[s for _, s in groups])
            pairs = [[f"{groups[i][0]} and {groups[j][0]}", _r(groups[i][1].mean() - groups[j][1].mean(), 2), _r(tk.pvalue[i, j], 4)] for i in range(len(groups)) for j in range(i + 1, len(groups))]
            apart = [x[0] for x in pairs if x[2] < ALPHA]
            extra = {"title": "Which groups differ (Tukey HSD)", "columns": ["Pair", "Difference in means", "p"], "rows": pairs}
            reading = reading.replace("ANOVA doesn’t say which: a post-hoc test (for example Tukey) is the next step.",
                                      f"Tukey’s test finds a clear difference between {'; '.join(apart[:6])}." if apart else "Tukey’s test doesn’t single out any one pair.")
    warn = [f"Some groups have fewer than 10 {_who()}; treat the result with care."] if any(len(s) < 10 for _, s in groups) else []
    rank = "Mann-Whitney U" if len(groups) == 2 else "Kruskal-Wallis"
    use = f"The assumptions don’t hold well here, so {rank} is the safer one to report." if bent or (len(groups) > 2 and not even) else f"The assumptions look fine, so {'the t-test' if len(groups) == 2 else 'ANOVA'} is the one to report."
    return {"tool": "compare_groups", "title": f"{value} by {group}", "columns": [group, "N", "Mean", "SD", "Median"], "rows": rows,
            "test": test, "reading": reading + " " + alt, "warnings": warn, "checks": checks, "use": use, "extra": extra,
            "chart": {"type": "box", "x": str(value)[:80], "boxes": [_box(k, s) for k, s in groups]}, "note": NOTE}


def correlation(df, x, y) -> dict:
    from scipy import stats
    a, b = _numeric(_col(df, x)), _numeric(_col(df, y))
    keep = a.notna() & b.notna()
    a, b = a[keep], b[keep]
    if len(a) < 5:
        raise AnalysisError(f"Both columns need numbers for at least 5 {_who()}.")
    if a.nunique() < 2 or b.nunique() < 2:
        raise AnalysisError(f"A column with the same value for {_all_('everyone', 'every record')} can't be correlated.")
    r, p = stats.pearsonr(a, b)
    rho, ps = stats.spearmanr(a, b)
    size = "very weak" if abs(r) < 0.1 else "weak" if abs(r) < 0.3 else "moderate" if abs(r) < 0.5 else "strong"
    direction = "positive (both go up together)" if r > 0 else "negative (one goes up as the other goes down)"
    reading = (f"Pearson r({len(a) - 2}) = {r:.2f}, {_p_text(p)}; Spearman ρ = {rho:.2f}, {_p_text(ps)}. "
               + (f"There’s a {size} {direction} relationship between “{x}” and “{y}”." if p < ALPHA
                  else f"There’s no clear linear relationship between “{x}” and “{y}”.")
               + " Correlation doesn’t show cause.")
    rows = [["Pearson r", _r(r), _r(p, 4)], ["Spearman ρ", _r(rho), _r(ps, 4)]]
    checks = [_normal(a, f"“{x}”"), _normal(b, f"“{y}”")]
    z = lambda s: ((s - s.mean()) / s.std(ddof=1)).abs()
    far = int(((z(a) > 3.29) | (z(b) > 3.29)).sum())
    checks.append(_chk(far == 0, "No extreme values pulling the line." if not far else f"{far} extreme value{'s' if far != 1 else ''} could be pulling the line. Check {'them' if far != 1 else 'it'} against your records."))
    curved = abs(rho) - abs(r) > 0.1
    checks.append(_chk(not curved, "The link looks roughly like a straight line." if not curved else "The link may be a curve rather than a straight line. Look at the chart."))
    use = "The assumptions don’t hold well here, so Spearman is the safer one to report." if any(c["ok"] is False for c in checks) else "The assumptions look fine, so Pearson is the one to report."
    return {"tool": "correlation", "title": f"{x} and {y}", "columns": ["Measure", "Value", "p"], "rows": rows,
            "test": {"name": "Correlation", "pearson_r": _r(r), "p": _r(p, 4), "spearman_rho": _r(rho), "p_spearman": _r(ps, 4), "n": int(len(a))},
            "reading": reading, "warnings": [], "checks": checks, "use": use, "chart": _scatter(a, b, x, y), "note": NOTE}


def _scatter(a, b, x, y) -> dict:
    import numpy as np
    slope, start = np.polyfit(a.astype(float), b.astype(float), 1)
    pts = pd.DataFrame({"a": a, "b": b})
    pts = pts.sample(300, random_state=1) if len(pts) > 300 else pts
    return {"type": "scatter", "x": str(x)[:80], "y": str(y)[:80], "points": [[_r(i), _r(j)] for i, j in pts.values.tolist()], "line": [_r(slope, 6), _r(start, 6)]}


def paired(df, before, after) -> dict:
    from scipy import stats
    a, b = _numeric(_col(df, before)), _numeric(_col(df, after))
    keep = a.notna() & b.notna()
    a, b = a[keep], b[keep]
    if len(a) < 5:
        raise AnalysisError(f"Both columns need numbers for the same 5 {_who()} or more.")
    d = b - a
    if d.nunique() < 2:
        raise AnalysisError(_all_("Everyone", "Every record") + " changed by the same amount, so there's nothing to test.")
    t, p = stats.ttest_rel(b, a)
    w, pw = stats.wilcoxon(b, a)
    dz = float(d.mean() / d.std(ddof=1))
    size = "negligible" if abs(dz) < 0.2 else "small" if abs(dz) < 0.5 else "medium" if abs(dz) < 0.8 else "large"
    half = float(stats.t.ppf(0.975, len(d) - 1) * d.std(ddof=1) / math.sqrt(len(d)))
    checks = [_normal(d, "The differences"), _chk(None, "Both numbers in a row should come from the same " + _who(1) + ".")]
    return {"tool": "paired", "title": f"{before} and {after}", "columns": ["", "N", "Mean", "SD", "Median"],
            "rows": [[str(k), len(s), _r(s.mean(), 2), _r(s.std(ddof=1), 2), _r(s.median(), 2)] for k, s in ((before, a), (after, b), ("Change", d))],
            "test": {"name": "Paired-samples t-test", "t": _r(t), "df": len(d) - 1, "p": _r(p, 4), "cohens_dz": _r(dz), "ci": [_r(d.mean() - half), _r(d.mean() + half)],
                     "alternative": {"name": "Wilcoxon signed-rank", "w": _r(w, 1), "p": _r(pw, 4)}, "n": int(len(d))},
            "reading": f"Paired t-test: t({len(d) - 1}) = {t:.2f}, {_p_text(p)}, Cohen’s dz = {dz:.2f} ({size}). "
                       + (f"“{after}” was {'higher' if d.mean() > 0 else 'lower'} than “{before}” by {abs(d.mean()):.2f} on average (95% interval {d.mean() - half:.2f} to {d.mean() + half:.2f}), which is unlikely to be chance."
                          if p < ALPHA else f"The average change from “{before}” to “{after}” ({d.mean():.2f}) could be chance.")
                       + f" Wilcoxon signed-rank (no normality assumption): W = {w:.1f}, {_p_text(pw)}. Without a comparison group, this can’t show what caused a change.",
            "warnings": [], "checks": checks, "use": "The differences aren’t normally shaped, so Wilcoxon is the safer one to report." if checks[0]["ok"] is False else "The assumptions look fine, so the paired t-test is the one to report.",
            "chart": {"type": "box", "x": "Value", "boxes": [_box(before, a), _box(after, b)]}, "note": NOTE}


def _score(series, name) -> pd.Series:
    """Numbers as they are; a rating scale as 1, 2, 3... in its order."""
    v = describe_column(name, series)
    if v.kind == "likert":
        codes = {str(k).strip().lower(): i for i, k in enumerate(v.scale, 1)}
        from protools.describe import LIKERT_ALIASES
        return _cats(series).map(lambda x: None if x is None else codes.get(LIKERT_ALIASES.get(x.lower(), x.lower()), codes.get(x.lower()))).astype(float)
    return _numeric(series)


def reliability(df, items) -> dict:
    if len(items) < 2:
        raise AnalysisError("Choose at least two questions that measure the same thing.")
    X = pd.DataFrame({c: _score(_col(df, c), c) for c in items})
    n0, X = len(X), X.dropna()
    if len(X) < 10:
        raise AnalysisError(_all_("At least 10 people need to have answered every question you chose, on a scale or as numbers.", "At least 10 records need a value in every column you chose, on a scale or as numbers."))
    flat = [c for c in items if X[c].nunique() < 2]
    if flat:
        raise AnalysisError(f"{_all_('Everyone gave the same answer to', 'Every record has the same value for')} “{flat[0]}”. Leave it out.")

    def alpha(Z):
        k = Z.shape[1]
        return k / (k - 1) * (1 - Z.var(ddof=1).sum() / Z.sum(axis=1).var(ddof=1)) if k > 1 and Z.sum(axis=1).var(ddof=1) > 0 else None
    a = alpha(X)
    if a is None:
        raise AnalysisError("Those answers cancel each other out, so reliability can't be worked out.")
    rows, turned = [], []
    for c in items:
        rest = X.drop(columns=[c])
        ri = float(X[c].corr(rest.sum(axis=1))) if rest.sum(axis=1).nunique() > 1 else None
        rows.append([c, _r(X[c].mean(), 2), _r(X[c].std(ddof=1), 2), _r(ri, 2), _r(alpha(rest), 2) if len(items) > 2 else None])
        if ri is not None and ri < 0:
            turned.append(c)
    word = "excellent" if a >= 0.9 else "good" if a >= 0.8 else "acceptable" if a >= 0.7 else "questionable" if a >= 0.6 else "poor"
    return {"tool": "reliability", "title": f"Reliability of {len(items)} questions", "columns": ["Question", "Mean", "SD", "Link to the rest", "Alpha if dropped"], "rows": rows,
            "test": {"name": "Cronbach’s alpha", "alpha": _r(a), "items": len(items), "n": len(X)},
            "reading": f"Cronbach’s α = {a:.2f} for {len(items)} questions, N = {len(X)}. That’s usually called {word}. Most departments want 0.70 or more."
                       + (f" {n0 - len(X)} {_all_('people who skipped a question', 'records with a blank')} were left out." if n0 > len(X) else ""),
            "warnings": [f"{'These questions run' if len(turned) > 1 else 'This question runs'} the opposite way to the others: {', '.join('“' + t + '”' for t in turned[:5])}. If {'they’re' if len(turned) > 1 else 'it’s'} worded negatively, reverse the scores and run this again."] if turned else [],
            "checks": [_chk(None, "The questions should all measure one idea. That’s your judgement, not something the numbers can show."), _chk(len(X) >= 30, f"{len(X)} {_all_('people answered every question', 'records have every value')}" + (" (30 or more is better)." if len(X) < 30 else "."))],
            "chart": None, "note": NOTE}


def _design(df, outcome, predictors):
    """Columns for a regression: numbers and rating scales as they are, groups as 0/1 against the most common group."""
    if not predictors:
        raise AnalysisError("Choose at least one thing that might explain the outcome.")
    if outcome in predictors:
        raise AnalysisError("The outcome can't also be one of the explanations.")
    cols, terms, notes = {}, [], []
    for c in predictors:
        v = describe_column(c, _col(df, c))
        x = _score(df[c], c)
        if v.kind in ("numeric", "likert") or (v.stats and x.notna().sum() >= 0.98 * max(1, v.valid)):
            cols[c] = x
            terms.append((c, c))
            continue
        s = _cats(df[c])
        counts = s.value_counts()
        if len(counts) < 2 or len(counts) > 10:
            raise AnalysisError(f"“{c}” needs numbers, or between 2 and 10 groups.")
        base = counts.index[0]
        notes.append(f"“{c}” is compared with “{base}”, its largest group.")
        for g in sorted(counts.index[1:], key=str):
            cols[(c, g)] = s.map(lambda v_, g=g: None if v_ is None else float(v_ == g)).astype(float)
            terms.append(((c, g), f"{c}: {g}"))
    return cols, terms, notes


def _vif(X):
    import numpy as np
    if X.shape[1] < 2:
        return [1.0]
    R = np.corrcoef(X, rowvar=False)
    return np.diag(np.linalg.inv(R)).tolist()


def _ready(y, cols, terms, need):
    import numpy as np
    F = pd.DataFrame({"y": y, **{str(i): cols[k] for i, (k, _) in enumerate(terms)}})
    n0, F = len(F), F.dropna()
    X = F.drop(columns=["y"]).to_numpy(float)
    if len(F) < need:
        raise AnalysisError(f"Only {len(F)} {_all_('people have an answer', 'records have a value')} for everything you chose. This needs at least {need}.")
    flat = [terms[i][1] for i in range(X.shape[1]) if len(set(X[:, i])) < 2]
    if flat:
        raise AnalysisError(f"“{flat[0]}” is the same for {_all_("everyone who's", "every record that's")} left, so it can't explain anything. Leave it out.")
    if np.linalg.matrix_rank(np.column_stack([np.ones(len(X)), (X - X.mean(0)) / X.std(0)])) < X.shape[1] + 1:
        raise AnalysisError("Two of those say exactly the same thing, so their effects can't be told apart. Leave one out.")
    return F["y"].to_numpy(float), X, n0 - len(F)


def linear(df, outcome, predictors) -> dict:
    import numpy as np
    from scipy import stats
    cols, terms, notes = _design(df, outcome, predictors)
    y, X, dropped = _ready(_score(_col(df, outcome), outcome), cols, terms, max(10, len(terms) + 5))
    if len(set(y)) < 3:
        raise AnalysisError(f"“{outcome}” needs to be numbers with more than two different values. For a yes or no outcome, choose logistic regression.")
    n, k = X.shape
    A = np.column_stack([np.ones(n), X])
    inv = np.linalg.inv(A.T @ A)
    beta = inv @ A.T @ y
    e = y - A @ beta
    sse, sst = float(e @ e), float(((y - y.mean()) ** 2).sum())
    dof = n - k - 1
    if sse <= 1e-12 * sst:
        raise AnalysisError("Those columns predict the outcome perfectly, which usually means one was calculated from another. Leave it out.")
    se = np.sqrt(np.diag(inv) * sse / dof)
    tv = beta / se
    pv = 2 * stats.t.sf(np.abs(tv), dof)
    q = stats.t.ppf(0.975, dof)
    r2 = 1 - sse / sst
    f = (r2 / k) / ((1 - r2) / dof)
    pf = float(stats.f.sf(f, k, dof))
    std = beta[1:] * X.std(0, ddof=1) / y.std(ddof=1)
    names = ["Constant"] + [t for _, t in terms]
    rows = [[names[i], _r(beta[i]), _r(se[i]), _r(std[i - 1], 2) if i else None, _r(tv[i], 2), _r(pv[i], 4), f"{beta[i] - q * se[i]:.2f} to {beta[i] + q * se[i]:.2f}"] for i in range(k + 1)]
    vif = _vif(X)
    g = np.column_stack([np.ones(n), X])
    u = e * e
    c = np.linalg.lstsq(g, u, rcond=None)[0]
    lm = n * (1 - float(((u - g @ c) ** 2).sum()) / float(((u - u.mean()) ** 2).sum()))
    pbp = float(stats.chi2.sf(lm, k))
    checks = [_normal(e, "What’s left over (residuals)"), _chk(pbp >= ALPHA, f"The spread of the residuals is {'even' if pbp >= ALPHA else 'uneven'} (Breusch-Pagan {_p_text(pbp)})." + ("" if pbp >= ALPHA else " The p-values may be too confident.")),
              _chk(max(vif) < 5, "The explanations don’t overlap much" + f" (highest VIF {max(vif):.1f})." if max(vif) < 5 else f"Some explanations overlap a lot (highest VIF {max(vif):.1f}), so their separate effects are hard to trust."),
              _chk(n >= 10 * k, f"{n} {_who()} for {k} explanation{'s' if k != 1 else ''}" + (" (at least 10 each is the usual rule)." if n < 10 * k else "."))]
    sig = [(names[i], beta[i]) for i in range(1, k + 1) if pv[i] < ALPHA]
    others = ", with the others held the same" if k > 1 else ""
    reading = (f"F({k}, {dof}) = {f:.2f}, {_p_text(pf)}, R² = {r2:.2f}, adjusted R² = {1 - (1 - r2) * (n - 1) / dof:.2f}. The model explains {100 * r2:.0f}% of the differences in “{outcome}”. "
               + (" ".join(f"“{t}”: “{outcome}” is {abs(b):.2f} {'higher' if b > 0 else 'lower'} for {'that group' if ': ' in t else 'each extra 1'}{others}." for t, b in sig[:6]) if sig else "None of the explanations is clearly linked to the outcome on its own.")
               + " This shows a link, not a cause.")
    return {"tool": "linear", "title": f"What goes with {outcome}", "columns": ["Explanation", "B", "SE", "Beta", "t", "p", "95% interval"], "rows": rows,
            "test": {"name": "Linear regression", "f": _r(f), "df": [k, dof], "p": _r(pf, 4), "r2": _r(r2), "adj_r2": _r(1 - (1 - r2) * (n - 1) / dof), "bp_p": _r(pbp, 4), "max_vif": _r(max(vif), 2), "n": n},
            "reading": reading, "warnings": notes + ([f"{dropped} {_who()} with a blank in any of these columns were left out."] if dropped else []), "checks": checks, "use": None,
            "chart": _scatter(pd.Series(X[:, 0]), pd.Series(y), terms[0][1], outcome) if k == 1 and len(set(X[:, 0])) > 2 else
            {"type": "effects", "x": "Effect (B) with 95% interval", "zero": 0, "rows": [[names[i][:40], _r(beta[i]), _r(beta[i] - q * se[i]), _r(beta[i] + q * se[i])] for i in range(1, k + 1)]}, "note": NOTE}


def logistic(df, outcome, predictors) -> dict:
    import numpy as np
    from scipy import stats
    s = _cats(_col(df, outcome))
    vals = s.dropna().value_counts()
    if len(vals) != 2:
        raise AnalysisError(f"“{outcome}” needs exactly two answers, such as Yes and No. It has {len(vals)}.")
    yes = next((v for v in vals.index if v.lower() in ("yes", "1", "1.0", "true", "positive", "present", "infected", "pass", "passed")), sorted(vals.index, key=str)[-1])
    cols, terms, notes = _design(df, outcome, predictors)
    y, X, dropped = _ready(s.map(lambda v: None if v is None else float(v == yes)).astype(float), cols, terms, max(20, len(terms) + 10))
    if len(set(y)) < 2:
        raise AnalysisError(f"After leaving out blanks, {_all_('everyone', 'every record')} has the same outcome.")
    n, k = X.shape
    mu, sd = X.mean(0), X.std(0)
    A = np.column_stack([np.ones(n), (X - mu) / sd])
    b, done = np.zeros(k + 1), False
    for _ in range(60):
        pr = 1 / (1 + np.exp(-np.clip(A @ b, -35, 35)))
        H = A.T @ (A * (pr * (1 - pr))[:, None])
        try:
            step = np.linalg.solve(H, A.T @ (y - pr))
        except np.linalg.LinAlgError:
            break
        b = b + step
        if np.abs(step).max() < 1e-9:
            done = True
            break
        if np.abs(b).max() > 25:
            break
    if not done:
        raise AnalysisError("One of those explanations splits the outcome perfectly, so odds can't be worked out. Check it with a cross-tab, or leave it out.")
    pr = 1 / (1 + np.exp(-(A @ b)))
    cov = np.linalg.inv(A.T @ (A * (pr * (1 - pr))[:, None]))
    B = b[1:] / sd
    se = np.sqrt(np.diag(cov))[1:] / sd
    z = B / se
    pv = 2 * stats.norm.sf(np.abs(z))
    ll = float((y * np.log(pr) + (1 - y) * np.log(1 - pr)).sum())
    m = y.mean()
    ll0 = float(n * (m * math.log(m) + (1 - m) * math.log(1 - m)))
    lr = 2 * (ll - ll0)
    plr = float(stats.chi2.sf(lr, k))
    r2n = (1 - math.exp(2 * (ll0 - ll) / n)) / (1 - math.exp(2 * ll0 / n))
    names = [t for _, t in terms]
    lo, hi = np.exp(B - 1.959964 * se), np.exp(B + 1.959964 * se)
    rows = [[names[i], _r(B[i]), _r(se[i]), _r(np.exp(B[i]), 2), f"{lo[i]:.2f} to {hi[i]:.2f}", _r(pv[i], 4)] for i in range(k)]
    vif, few = _vif(X), int(min(y.sum(), n - y.sum()))
    sig = [(names[i], float(np.exp(B[i]))) for i in range(k) if pv[i] < ALPHA]
    others = ", with the others held the same" if k > 1 else ""
    reading = (f"χ²({k}, N = {n}) = {lr:.2f}, {_p_text(plr)}, Nagelkerke R² = {r2n:.2f}. The outcome counted is “{yes}”. "
               + (" ".join(f"“{t}”: the odds of “{yes}” are {o if o >= 1 else 1 / o:.2f} times {'higher' if o >= 1 else 'lower'} for {'that group' if ': ' in t else 'each extra 1'}{others}." for t, o in sig[:6]) if sig else "None of the explanations is clearly linked to the outcome on its own.")
               + " Odds aren’t the same as chances, and this shows a link, not a cause.")
    return {"tool": "logistic", "title": f"What goes with {outcome} = {yes}", "columns": ["Explanation", "B", "SE", "Odds ratio", "95% interval", "p"], "rows": rows,
            "test": {"name": "Logistic regression", "chi2": _r(lr), "df": k, "p": _r(plr, 4), "nagelkerke_r2": _r(r2n), "outcome": yes, "n": n}, "reading": reading,
            "warnings": notes + ([f"{dropped} {_who()} with a blank in any of these columns were left out."] if dropped else []),
            "checks": [_chk(few >= 10 * k, f"The rarer outcome happened to {few} {_who()}, for {k} explanation{'s' if k != 1 else ''} (at least 10 each is the usual rule)."),
                       _chk(max(vif) < 5, f"The explanations don’t overlap much (highest VIF {max(vif):.1f})." if max(vif) < 5 else f"Some explanations overlap a lot (highest VIF {max(vif):.1f}), so their separate effects are hard to trust."),
                       _chk(None, f"Each row should be a different {_who(1)}.")], "use": None,
            "chart": {"type": "effects", "x": "Odds ratio with 95% interval (log scale)", "zero": 1, "log": True, "rows": [[names[i][:40], _r(np.exp(B[i])), _r(lo[i]), _r(hi[i])] for i in range(k)]}, "note": NOTE}


MANY = {"reliability": ("items", 40), "linear": ("predictors", 12), "logistic": ("predictors", 12)}
TOOLS = {"frequencies": (frequencies, ("col",)), "describe": (describe, ("col",)), "crosstab": (crosstab, ("row", "col")),
         "compare_groups": (compare_groups, ("value", "group")), "correlation": (correlation, ("x", "y")), "paired": (paired, ("before", "after")),
         "reliability": (reliability, ("items",)), "linear": (linear, ("outcome", "predictors")), "logistic": (logistic, ("outcome", "predictors"))}


def tidy_args(tool: str, args: dict) -> dict:
    """The arguments a run was made with, in one fixed form, so it can be stored and run again."""
    if tool not in TOOLS:
        raise AnalysisError("Choose an analysis.")
    args, out = args if isinstance(args, dict) else {}, {}
    for n in TOOLS[tool][1]:
        v = args.get(n)
        if tool in MANY and MANY[tool][0] == n:
            v = list(dict.fromkeys(str(x) for x in v if str(x))) if isinstance(v, list) else []
            if len(v) > MANY[tool][1]:
                raise AnalysisError(f"Choose up to {MANY[tool][1]} columns.")
        else:
            v = str(v or "")
        if not v:
            raise AnalysisError("Choose the columns to use.")
        out[n] = v
    single = [v for v in out.values() if isinstance(v, str)]
    if len(set(single)) < len(single):
        raise AnalysisError("Choose two different columns.")
    return out


def run(df: pd.DataFrame, tool: str, args: dict, people: bool = False) -> dict:
    """people: the rows are answers to an Omixa questionnaire. Anything else could be countries or samples, so they’re “records”."""
    args = tidy_args(tool, args)
    df = df.set_axis([str(c) for c in df.columns], axis=1)
    if df.columns.duplicated().any():
        raise AnalysisError("Two columns have the same name. Rename one first.")
    was = _PEOPLE.set(people)
    try:
        return TOOLS[tool][0](df, *args.values())
    finally:
        _PEOPLE.reset(was)
