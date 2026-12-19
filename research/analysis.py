"""Automated statistical tools for research projects, each with a plain-English reading of the result.

These are automated: they choose the usual test for the data shape, report the numbers a supervisor expects
(statistic, degrees of freedom, p-value, effect size) and say what the result does and doesn't show. They never
claim more than the test supports, and every result says it should be checked with a supervisor.

Tools:
  frequencies(df, col)                    counts and percentages (Free)
  crosstab(df, row, col)                  table + chi-square test of independence, Cramer's V (Free)
  compare_groups(df, value, group)        2 groups: independent t-test (Welch) + Mann-Whitney U;
                                          3+ groups: one-way ANOVA + Kruskal-Wallis (Pro)
  correlation(df, x, y)                   Pearson r and Spearman rho (Pro)
"""
from __future__ import annotations

import math

import pandas as pd

from protools.describe import describe_column

ALPHA = 0.05
NOTE = "Automated result. Check the choice of test and the reading with your supervisor before you report it."
FREE_TOOLS = {"frequencies", "crosstab"}


class AnalysisError(Exception):
    pass


def _r(x, n=3):
    try:
        return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n)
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
            "reading": f"{total} people answered. The most common answer was “{top[0]}” ({top[1]}, {top[2]}%)."
                       + (f" {len(df) - total} left it blank." if len(df) - total else ""),
            "note": NOTE}


def crosstab(df, row, col) -> dict:
    from scipy import stats
    a, b = _cats(_col(df, row)), _cats(_col(df, col))
    keep = a.notna() & b.notna()
    if keep.sum() < 5:
        raise AnalysisError("Too few people answered both questions to compare them.")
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
        warn.append(f"{round(small * 100)}% of cells expect fewer than 5 people, so chi-square may not be reliable. "
                    "Combine small groups, or ask your supervisor about Fisher’s exact test.")
    cols = [str(c) for c in t.columns]
    rows = [[str(idx)] + [int(x) for x in t.loc[idx].tolist()] + [int(t.loc[idx].sum())] for idx in t.index]
    rows.append(["Total"] + [int(x) for x in t.sum(axis=0).tolist()] + [n])
    return {"tool": "crosstab", "title": f"{row} by {col}", "columns": [row] + cols + ["Total"], "rows": rows,
            "test": {"name": "Chi-square test of independence", "chi2": _r(chi2), "df": int(dof), "p": _r(p, 4),
                     "cramers_v": _r(v), "n": n}, "reading": reading, "warnings": warn, "note": NOTE}


def compare_groups(df, value, group) -> dict:
    from scipy import stats
    y, g = _numeric(_col(df, value)), _cats(_col(df, group))
    keep = y.notna() & g.notna()
    y, g = y[keep], g[keep]
    groups = [(str(k), y[g == k]) for k in sorted(g.unique(), key=str)]
    groups = [(k, s) for k, s in groups if len(s) >= 2]
    if len(groups) < 2:
        raise AnalysisError(f"“{value}” needs numbers, and “{group}” needs at least two groups with 2+ people each.")
    if len(groups) > 12:
        raise AnalysisError("Too many groups to compare. Pick a column with fewer answers.")
    rows = [[k, len(s), _r(s.mean(), 2), _r(s.std(ddof=1), 2), _r(s.median(), 2)] for k, s in groups]
    n = int(sum(len(s) for _, s in groups))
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
    warn = [f"Some groups have fewer than 10 people; treat the result with care."] if any(len(s) < 10 for _, s in groups) else []
    return {"tool": "compare_groups", "title": f"{value} by {group}", "columns": [group, "N", "Mean", "SD", "Median"], "rows": rows,
            "test": test, "reading": reading + " " + alt, "warnings": warn, "note": NOTE}


def correlation(df, x, y) -> dict:
    from scipy import stats
    a, b = _numeric(_col(df, x)), _numeric(_col(df, y))
    keep = a.notna() & b.notna()
    a, b = a[keep], b[keep]
    if len(a) < 5:
        raise AnalysisError("Both columns need numbers for at least 5 people.")
    if a.nunique() < 2 or b.nunique() < 2:
        raise AnalysisError("A column with the same value for everyone can't be correlated.")
    r, p = stats.pearsonr(a, b)
    rho, ps = stats.spearmanr(a, b)
    size = "very weak" if abs(r) < 0.1 else "weak" if abs(r) < 0.3 else "moderate" if abs(r) < 0.5 else "strong"
    direction = "positive (both go up together)" if r > 0 else "negative (one goes up as the other goes down)"
    reading = (f"Pearson r({len(a) - 2}) = {r:.2f}, {_p_text(p)}; Spearman ρ = {rho:.2f}, {_p_text(ps)}. "
               + (f"There’s a {size} {direction} relationship between “{x}” and “{y}”." if p < ALPHA
                  else f"There’s no clear linear relationship between “{x}” and “{y}”.")
               + " Correlation doesn’t show cause.")
    rows = [["Pearson r", _r(r), _r(p, 4)], ["Spearman ρ", _r(rho), _r(ps, 4)]]
    return {"tool": "correlation", "title": f"{x} and {y}", "columns": ["Measure", "Value", "p"], "rows": rows,
            "test": {"name": "Correlation", "pearson_r": _r(r), "p": _r(p, 4), "spearman_rho": _r(rho), "p_spearman": _r(ps, 4), "n": int(len(a))},
            "reading": reading, "warnings": [], "note": NOTE}


TOOLS = {"frequencies": (frequencies, ("col",)), "crosstab": (crosstab, ("row", "col")),
         "compare_groups": (compare_groups, ("value", "group")), "correlation": (correlation, ("x", "y"))}


def run(df: pd.DataFrame, tool: str, args: dict) -> dict:
    if tool not in TOOLS:
        raise AnalysisError("Choose an analysis.")
    fn, names = TOOLS[tool]
    vals = [str((args or {}).get(n) or "") for n in names]
    if any(not v for v in vals):
        raise AnalysisError("Choose the columns to use.")
    if len(set(vals)) < len(vals):
        raise AnalysisError("Choose two different columns.")
    return fn(df, *vals)
