"""The step-by-step plan for one project, worked out from its study details and from what has really been done.

A step is finished only when Omixa can see the evidence (a dataset is there, an analysis was run) or the owner ticked
it because it happens outside Omixa (reading, lab work, writing). There is no percentage: steps aren't equal in size.

  done         finished
  ready        can be worked on now
  approve      waiting for the owner to say yes
  waiting      something earlier has to happen first (named in 'after')
"""
from __future__ import annotations

import time

from research import history, spec, writeup
from research.projects import ProjectError, get_for, owned


def _steps(p: dict, r: dict, events: list[dict], supervisor_commented: bool, papers: list[dict] = (), text: dict = {}) -> list[dict]:
    s, marks = r["spec"], r["steps"]
    must = [g for g in spec.gaps(s) if g["must"]] if r["version"] else [None]
    defined = bool(r["version"]) and not must
    approved = r["approved"] or None
    current = bool(approved and approved.get("version") == r["version"])
    from research import datasets as D
    everything = p.get("datasets") or []
    datasets = [d for d in everything if not D.is_simulated(d)]       # practice data is never evidence that a step is done
    runs = [e for e in events if e["kind"] == "analysis"]
    current_version = {d["id"]: D.versions(d)[-1]["n"] for d in datasets}
    runs_now = [e for e in runs if (m := e.get("meta") or {}).get("dataset") in current_version and (m.get("version") or 1) == current_version[m["dataset"]]]
    out = []

    def add(key, title, note, done=False, after=(), manual=False, tab=None, link=None, state=None):
        if manual and key in marks:
            done = True
        out.append({"key": key, "title": title, "note": note, "done": bool(done), "after": list(after), "manual": manual,
                    "tab": tab, "link": link, "state": state, "marked_at": (marks.get(key) or {}).get("at")})

    add("define", "Write your study details",
        "All the key details are in." if defined else "Nothing written yet." if not r["version"]
        else f"{len(must)} key question{'s' if len(must) != 1 else ''} still to answer.", done=defined, tab="details")
    note = "Read through your details and this plan, then approve."
    if current:
        note = "You approved this plan."
    elif approved:
        note = "You changed your study details after approving. Check the plan again and approve it."
    add("approve", "Approve the plan", note, done=current, after=["define"], state="approve")
    done_text = sum(1 for t in text.values() if t)
    written = (f"{done_text} of {len(text)} sections written in Omixa. " if done_text else "Omixa puts your records together in Word, and you write the rest. ") + "Tick this when your chapters are done."
    n, read = len(papers), sum(1 for x in papers if x.get("read") in ("abstract", "full"))
    add("literature", "Read what’s already published",
        f"{n} source{'s' if n != 1 else ''} saved, {read} read. Tick this when your reading is done." if n
        else "Search journals and save what’s useful. Tick this when your reading is done.",
        after=["define"], manual=True, tab="sources")

    if s["design"] == "review":
        add("write", "Write up", written, after=["literature"], manual=True, tab="writeup")
    else:
        people = s["design"] in ("survey", "qualitative", "mixed")
        before = ["approve"]
        if s["ethics"] in ("needed", "applied") or (people and not s["ethics"]):
            add("ethics", "Get ethics approval", {"applied": "You’ve applied. Change it to approved in your study details when it comes through.",
                                                  "needed": "Apply through your department before you collect anything."}.get(
                s["ethics"], "Ask your department if you need it, then record the answer in your study details."), after=["define"], tab="details")
            before = ["approve", "ethics"]
        collect_after = before
        if s["design"] in ("survey", "mixed") and s["source"] != "secondary":
            add("instrument", "Prepare your questionnaire", "Build it in Omixa or use your own, and test it on a few people first.",
                done=any(D.was(d, "questionnaire") for d in datasets), after=["approve"], manual=True, link="/questionnaires")
            collect_after = before + ["instrument"]
        elif s["design"] == "qualitative":
            add("instrument", "Prepare your interview guide", "Test it on one or two people first.", after=["approve"], manual=True)
            collect_after = before + ["instrument"]
        elif s["design"] == "experiment":
            add("experiment", "Carry out the experiment", "This happens in your lab. Record results in a spreadsheet, one row per sample.",
                after=before, manual=True)
            collect_after = ["experiment"]
        if s["design"] == "qualitative":
            add("data", "Collect your interviews", "Omixa doesn’t analyse recordings or transcripts yet. Tick this when you’ve finished.",
                done=False, after=collect_after, manual=True)
            add("analyse", "Analyse your themes", "Tick this when you’ve finished coding.", after=["data"], manual=True)
        else:
            most = max((d.get("rows") or 0 for d in datasets), default=0)
            if not datasets:
                note = "You only have practice data so far. Add your real responses or a file." if everything else "Add your responses or a file."
            elif s["sample_size"] and most < s["sample_size"]:
                note = f"Your largest dataset has {most:,} rows. You planned for {s['sample_size']:,}."
            else:
                note = f"{len(datasets)} dataset{'s' if len(datasets) != 1 else ''} added, {most:,} rows in the largest."
            enough = bool(datasets) and not (s["sample_size"] and most < s["sample_size"])
            add("data", "Add your data", note, done=enough, after=collect_after, manual=bool(datasets), tab="data")
            add("clean", "Check and clean it", "In Data, choose Clean it. The cleaned copy comes back as a new version. Tick this if it’s already clean.",
                done=any((d.get("source") or {}).get("kind") == "cleaned" for d in datasets), after=["data"], manual=True, tab="data")
            add("analyse", "Run your analysis", f"{len(runs_now)} analys{'es' if len(runs_now) != 1 else 'is'} run on your current data."
                if runs_now else "Pick a test, or start with the ones suggested in your study details.",
                done=bool(runs_now), after=["clean"], tab="analyse")
        add("write", "Write up", written, after=["analyse", "literature"], manual=True, tab="writeup")
    shared = bool(p.get("shared_with"))
    add("review", "Get your supervisor’s comments", "Your supervisor has commented." if supervisor_commented
        else "Shared. No comments yet." if shared else "Share the project with them, or tick this if you did it in person.",
        done=supervisor_commented, after=["write"], manual=True, tab="feedback")
    return out


def _resolve(steps: list[dict]) -> list[dict]:
    done = {x["key"] for x in steps if x["done"]}
    titles = {x["key"]: x["title"] for x in steps}
    out = []
    for x in steps:
        waiting = [k for k in x["after"] if k in titles and k not in done]
        status = "done" if x["done"] else "waiting" if waiting else (x["state"] or "ready")
        out.append({k: x[k] for k in ("key", "title", "note", "manual", "tab", "link", "marked_at")}
                   | {"status": status, "after": [titles[k] for k in waiting] if status == "waiting" else []})
    return out


def _evidence(p: dict) -> tuple[list[dict], bool, list[dict]]:
    from research import sources
    from research.projects import COMMENTS, _store
    events = history.rows(p["id"])
    commented = any(c.get("author") != p["owner"] for c in _store().rec_find(COMMENTS, {"project": p["id"]}, limit=1000))
    return events, commented, [s for s in sources.rows(p["id"]) if s.get("type") != "dataset"]


def workspace(uid: str, pid: str) -> dict:
    """Everything the Overview, Study details and History tabs need. Supervisors can read it too."""
    p, role = get_for(uid, pid)
    r = spec.record(pid)
    events, commented, papers = _evidence(p)
    s = r["spec"]
    return {"role": role, "version": r["version"], "spec": s, "saved_at": r["updated_at"], "approved": r["approved"],
            "gaps": spec.gaps(s), "checks": spec.checks(s, p["title"]), "tests": spec.tests(s),
            "suggestions": spec.suggestions(s, p["title"]) if role == "owner" else {},
            "steps": _resolve(_steps(p, r, events, commented, papers, writeup.record(pid)["text"])), "history": history.public(events),
            "options": {"design": list(spec.DESIGNS.items()), "source": list(spec.SOURCES.items()),
                        "ethics": list(spec.ETHICS.items()), "kinds": list(spec.KINDS.items())}}


def approve(user: dict, pid: str, version) -> dict:
    owned(user["uid"], pid)
    r = spec.record(pid)
    if not r["version"]:
        raise ProjectError("Write your study details first.")
    if version != r["version"]:
        raise ProjectError("Your study details changed since this page loaded. Reload, check them, then approve.", 409)
    if any(g["must"] for g in spec.gaps(r["spec"])):
        raise ProjectError("Answer the key questions in your study details first.")
    if (r["approved"] or {}).get("version") != r["version"]:
        spec.touch(pid, {"approved": {"version": r["version"], "at": time.time(), "by": user["uid"]}})
        history.add(pid, user, "approved", "Plan approved", version=r["version"])
    return workspace(user["uid"], pid)


def mark(user: dict, pid: str, key: str, done: bool) -> dict:
    p = owned(user["uid"], pid)
    r = spec.record(pid)
    events, commented, papers = _evidence(p)
    step = next((x for x in _resolve(_steps(p, r, events, commented, papers, writeup.record(pid)["text"])) if x["key"] == key), None)
    if not step or not step["manual"]:
        raise ProjectError("Omixa works out that step by itself, so it can’t be ticked.")
    marks = dict(r["steps"])
    if done and key not in marks:
        marks[key] = {"at": time.time()}
        history.add(pid, user, "step", f"Marked as done: {step['title']}")
    elif not done and key in marks:
        marks.pop(key)
        history.add(pid, user, "step", f"Reopened: {step['title']}")
    spec.touch(pid, {"steps": marks})
    return workspace(user["uid"], pid)
