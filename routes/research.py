"""Omixa Research: projects, datasets, automated analysis, supervisor sharing and expert help (/api/research),
plus the pages (/research, /research/<id>) and the Paystack return for expert-help payments."""
import io
import logging
import re

from flask import Blueprint, jsonify, redirect, render_template, request, send_file

from accounts import auth, features
from config import Config
from research import advise, analysis, charts, cite, datasets, history, intake, library, mapping, plan, projects, runs, scholar, services, simulate, sources, spec, writeup

logger = logging.getLogger(__name__)
research_api = Blueprint("research_api", __name__)
research_pages = Blueprint("research_pages", __name__)


def _err(exc):
    body = {"error": exc.message, **getattr(exc, "extra", {})}
    return jsonify(body), exc.status


def _user():
    return auth.current_user_record()


def _body():
    return request.get_json(silent=True) or {}


def _client():
    from routes import billing
    return billing._client


def _base_url():
    return Config.PUBLIC_BASE_URL or request.host_url.rstrip("/")


# ------------------------------------------------------------------ projects
@research_api.get("/")
def list_projects():
    user, err = _user()
    if err:
        return err
    if "for" in request.args:          # choosing a project from the cleaner, a questionnaire or a connected form
        return jsonify({"projects": intake.choices(user, request.args.get("questionnaire", "")[:40], request.args.get("connection", "")[:40]),
                        "limit": features.limit(user, "research.projects")}), 200
    data = projects.list_for(user["uid"])
    projects.with_glance(user["uid"], data["mine"])
    return jsonify({**data, "levels": list(projects.LEVELS.items()), "stages": list(projects.STAGES.items()),
                    "services": [{"key": k, "label": v[0], "about": v[1]} for k, v in services.SERVICES.items()],
                    "packages": services.packages(),
                    "limit": features.limit(user, "research.projects"), "is_pro": features.tier(user) == "pro"}), 200


@research_api.post("/")
def create_project():
    user, err = _user()
    if err:
        return err
    b = _body()
    try:
        details = spec.clean(b["spec"]) if b.get("spec") else None          # checked first, so a mistake can't leave half a project
        p = projects.create(user, b.get("title"), b.get("level") or "undergraduate", b.get("field") or "", b.get("summary") or "")
        if details and details != spec.blank():
            spec.save(user, p["id"], details, 0)
        return jsonify({"project": projects.summary(p)}), 201
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.get("/<pid>")
def get_project(pid):
    user, err = _user()
    if err:
        return err
    try:
        v = projects.view(user["uid"], pid)
        who = "client" if v["role"] == "owner" else "supervisor"
        v["requests"] = [services.public_view(r, who) for r in services.for_project(pid)]
        v["comments"] = projects.comments(user["uid"], pid)
        v["tools"] = {t: features.can(user, "research.basic_stats" if t in analysis.FREE_TOOLS else "research.advanced_stats") for t in analysis.TOOLS}
        v["services"] = [{"key": k, "label": a, "about": b} for k, (a, b) in services.SERVICES.items()]
        v["packages"] = services.packages()
        v["levels"], v["stages"] = list(projects.LEVELS.items()), list(projects.STAGES.items())
        if v["role"] == "owner":
            from accounts.store import get_store
            from questionnaires import service as qs
            from connectors import sync
            v["connections"] = [{"id": c["id"], "name": c.get("name"), "provider": c.get("provider"), "rows": c.get("rows") or 0} for c in get_store().list_docs(sync.KIND, user["uid"])]
            v["questionnaires"] = [{"id": q["id"], "title": q.get("title"), "responses": q.get("responses", 0)}
                                   for q in qs.list_for(get_store(), user)["questionnaires"]]
        return jsonify({"project": v}), 200
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.post("/<pid>")
def update_project(pid):
    user, err = _user()
    if err:
        return err
    try:
        return jsonify({"project": projects.summary(projects.update(user["uid"], pid, _body()))}), 200
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.post("/<pid>/delete")
def delete_project(pid):
    user, err = _user()
    if err:
        return err
    try:
        projects.delete(user["uid"], pid)
        return jsonify({"ok": True}), 200
    except projects.ProjectError as exc:
        return _err(exc)


# ------------------------------------------------------------------ study design, plan and history
def _workspace(fn):
    user, err = _user()
    if err:
        return err
    try:
        return jsonify({"workspace": fn(user)}), 200
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.get("/<pid>/workspace")
def get_workspace(pid):
    return _workspace(lambda u: plan.workspace(u["uid"], pid))


@research_api.post("/<pid>/details")
def save_details(pid):
    b = _body()

    def go(u):
        spec.save(u, pid, b.get("spec"), b.get("version"))
        return plan.workspace(u["uid"], pid)
    return _workspace(go)


@research_api.post("/<pid>/plan/approve")
def approve_plan(pid):
    return _workspace(lambda u: plan.approve(u, pid, _body().get("version")))


@research_api.post("/<pid>/plan/steps/<key>")
def mark_step(pid, key):
    return _workspace(lambda u: plan.mark(u, pid, key[:30], _body().get("done") is True))


@research_api.get("/<pid>/details/versions")
def detail_versions(pid):
    user, err = _user()
    if err:
        return err
    try:
        return jsonify({"versions": spec.versions(user["uid"], pid)}), 200
    except projects.ProjectError as exc:
        return _err(exc)


# ------------------------------------------------------------------ published work: search, saved sources, references
def _sources(fn, status=200):
    user, err = _user()
    if err:
        return err
    try:
        return jsonify(fn(user)), status
    except projects.ProjectError as exc:
        return _err(exc)
    except scholar.ScholarError as exc:
        return jsonify({"error": str(exc)}), 400


def _lookup_allowed(u):
    from utils.security import check_limit
    ok, wait = check_limit("scholar", u["uid"], Config.RATE_LIMIT_SCHOLAR_PER_HOUR, 3600)
    if not ok:
        raise projects.ProjectError(f"You’ve done a lot of searching this hour. Try again in {max(1, round(wait / 60))} minutes.", 429)


@research_api.get("/<pid>/search")
def search_published(pid):
    def go(u):
        projects.owned(u["uid"], pid)
        _lookup_allowed(u)
        a = request.args
        return scholar.search(a.get("q"), a.get("what") or "papers", a.get("from"), a.get("to"), a.get("author") or "", a.get("journal") or "", (a.get("sense") or "")[:40])
    return _sources(go)


@research_api.get("/<pid>/sources")
def list_sources(pid):
    return _sources(lambda u: sources.view(u["uid"], pid, request.args.get("style") or "apa"))


@research_api.post("/<pid>/sources")
def add_source(pid):
    b = _body()

    def go(u):
        if b.get("typed") is not None:
            return {"source": sources.add_typed(u, pid, b["typed"], b.get("anyway") is True)}
        projects.owned(u["uid"], pid)
        if b.get("doi") and not scholar.doi(b["doi"]):
            raise scholar.ScholarError("That doesn’t look like a DOI. It should start with 10. and have a slash in it.")
        _lookup_allowed(u)
        return {"source": sources.add_found(u, pid, b)}
    return _sources(go, 201)


@research_api.post("/<pid>/sources/<sid>")
def update_source(pid, sid):
    return _sources(lambda u: {"source": sources.update(u, pid, sid, _body())})


@research_api.post("/<pid>/sources/<sid>/remove")
def remove_source(pid, sid):
    def go(u):
        sources.remove(u, pid, sid)
        return {"ok": True}
    return _sources(go)


@research_api.get("/<pid>/references.<fmt>")
def download_references(pid, fmt):
    user, err = _user()
    if err:
        return err
    try:
        p, _ = projects.get_for(user["uid"], pid)
    except projects.ProjectError as exc:
        return _err(exc)
    rows = sources.rows(pid)
    if fmt not in ("docx", "ris") or not rows:
        return jsonify({"error": "Save a source first." if fmt in ("docx", "ris") else "Not found."}), 400 if not rows else 404
    style = request.args.get("style")
    history.add(pid, user, "export", "References downloaded" + (" for Zotero or Mendeley" if fmt == "ris" else " in Word"))
    data = cite.to_ris(rows).encode("utf-8") if fmt == "ris" else cite.to_docx(p["title"], rows, style if style in cite.STYLES else "apa")
    return send_file(io.BytesIO(data), as_attachment=True, download_name=f"references.{fmt}",
                     mimetype="application/x-research-info-systems" if fmt == "ris" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


# ------------------------------------------------------------------ datasets
@research_api.post("/<pid>/datasets")
def add_dataset(pid):
    user, err = _user()
    if err:
        return err
    try:
        if "file" in request.files:
            f = request.files["file"]
            data = f.read(25 * 1024 * 1024 + 1)
            if len(data) > 25 * 1024 * 1024:
                return jsonify({"error": "Datasets can be up to 25 MB."}), 413
            d = projects.add_upload(user["uid"], pid, f.filename or "data.csv", data)
        else:
            b = _body()
            if b.get("questionnaire"):
                d = projects.add_from_questionnaire(user, pid, str(b["questionnaire"])[:40])
            elif b.get("job"):
                d = projects.add_from_job(user, pid, str(b["job"])[:40])
            elif b.get("connection"):
                d = projects.add_from_connection(user, pid, str(b["connection"])[:40])
            else:
                return jsonify({"error": "Choose where the data comes from."}), 400
        plan.remember(user, pid)
        return jsonify({"dataset": datasets.public(d)}), 201
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.get("/<pid>/datasets/<did>/rows")
def dataset_rows(pid, did):
    """The first rows, for the owner only: supervisors see columns and results, never raw answers."""
    def go(u):
        projects.owned(u["uid"], pid)
        df, _, _ = projects.dataset_frame(u["uid"], pid, did[:40])
        return {"columns": [str(c)[:120] for c in df.columns][:40], "rows": [{"cells": [str(v)[:80] for v in r]} for r in df.iloc[:20, :40].values.tolist()], "total": len(df)}
    return _sources(go)


@research_api.get("/<pid>/datasets/<did>/waiting")
def waiting_responses(pid, did):
    return _sources(lambda u: intake.waiting(u, pid, did[:40]))


@research_api.post("/<pid>/datasets/<did>/clean-again")
def clean_again(pid, did):
    return _dataset(lambda u: intake.clean_again(u, pid, did[:40]), 201)


@research_api.get("/<pid>/datasets/<did>/match")
def matching(pid, did):
    return _sources(lambda u: mapping.view(u["uid"], pid, did[:40]))


@research_api.post("/<pid>/datasets/<did>/match")
def save_matching(pid, did):
    return _sources(lambda u: mapping.save(u, pid, did[:40], _body()))


@research_api.post("/<pid>/datasets/<did>/suggest")
def suggest_analysis(pid, did):
    return _sources(lambda u: advise.suggest(u["uid"], pid, did[:40], _body()))


@research_api.post("/<pid>/datasets/<did>/remove")
def remove_dataset(pid, did):
    user, err = _user()
    if err:
        return err
    try:
        projects.remove_dataset(user["uid"], pid, did[:40])
        return jsonify({"ok": True}), 200
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.get("/<pid>/datasets/<did>/download")
def download_dataset(pid, did):
    user, err = _user()
    if err:
        return err
    try:
        data, d = projects.dataset_bytes_for_owner(user["uid"], pid, did[:40])
    except projects.ProjectError as exc:
        return _err(exc)
    history.add(pid, user, "export", f"Data downloaded: {d['name']}, version {datasets.versions(d)[-1]['n']}", dataset=d["id"])
    return _send_dataset(data, d, d["ext"])


def _send_dataset(data, d, ext, n=None):
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", d["name"])[:80].strip() or "dataset"
    return send_file(io.BytesIO(data), as_attachment=True, download_name=f"{'SIMULATED ' if datasets.is_simulated(d) else ''}{name}{f' version {n}' if n else ''}.{ext}")


def _dataset(fn, status=200):
    """Runs one dataset action and answers with the dataset as it now stands."""
    user, err = _user()
    if err:
        return err
    try:
        return jsonify({"dataset": datasets.public(fn(user))}), status
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.post("/<pid>/datasets/<did>/versions")
def add_dataset_version(pid, did):
    def go(u):
        if "file" in request.files:
            f = request.files["file"]
            data = f.read(25 * 1024 * 1024 + 1)
            if len(data) > 25 * 1024 * 1024:
                raise projects.ProjectError("Datasets can be up to 25 MB.", 413)
            return datasets.replace_with_file(u, pid, did[:40], f.filename or "data.csv", data)
        b = _body()
        if b.get("refresh"):
            return datasets.refresh(u, pid, did[:40])
        if isinstance(b.get("use"), int) and not isinstance(b.get("use"), bool):
            return datasets.use_version(u, pid, did[:40], b["use"])
        raise projects.ProjectError("Choose where the new version comes from.")
    return _dataset(go, 201)


@research_api.get("/<pid>/datasets/<did>/versions/<int:n>/download")
def download_dataset_version(pid, did, n):
    user, err = _user()
    if err:
        return err
    try:
        data, d, v = datasets.version_bytes(user["uid"], pid, did[:40], n)
    except projects.ProjectError as exc:
        return _err(exc)
    return _send_dataset(data, d, v["ext"], n)


@research_api.post("/<pid>/datasets/<did>/origin")
def dataset_origin(pid, did):
    b = _body()
    return _dataset(lambda u: datasets.set_origin(u, pid, did[:40], b.get("origin"), b.get("note")))


@research_api.post("/<pid>/datasets/<did>/clean")
def clean_dataset(pid, did):
    return _sources(lambda u: datasets.send_to_cleaning(u, pid, did[:40]), 201)


@research_api.get("/<pid>/datasets/<did>/check")
def check_dataset(pid, did):
    return _sources(lambda u: {"check": datasets.check(u["uid"], pid, did[:40])})


@research_api.get("/<pid>/simulate")
def simulate_defaults(pid):
    def go(u):
        projects.owned(u["uid"], pid)
        return simulate.defaults(spec.record(pid)["spec"])
    return _sources(go)


@research_api.post("/<pid>/simulate")
def simulate_data(pid):
    return _dataset(lambda u: datasets.add_simulated(u, pid, _body()), 201)


@research_api.get("/<pid>/datasets/<did>/variables")
def dataset_variables(pid, did):
    user, err = _user()
    if err:
        return err
    try:
        df, d, _ = projects.dataset_frame(user["uid"], pid, did[:40])
        return jsonify({"variables": analysis.variables(datasets.without_label(df)), "rows": len(df)}), 200
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.post("/<pid>/datasets/<did>/analyse")
def analyse(pid, did):
    user, err = _user()
    if err:
        return err
    b = _body()
    tool = str(b.get("tool") or "")
    need = "research.basic_stats" if tool in analysis.FREE_TOOLS else "research.advanced_stats"
    if not features.can(user, need):
        return jsonify({"error": "Omixa Pro adds this test. Frequencies and cross-tabs are free.", "upgrade_required": True}), 402
    try:
        saved = runs.run(user, pid, did[:40], tool, b.get("args") or {})
        features.use(user, need)
        return jsonify({"result": saved["result"], "run": saved, "automated": True}), 200
    except projects.ProjectError as exc:
        return _err(exc)
    except analysis.AnalysisError as exc:
        return jsonify({"error": str(exc)}), 400


@research_api.get("/<pid>/runs")
def list_runs(pid):
    return _sources(lambda u: {"runs": runs.listing(u["uid"], pid)})


@research_api.post("/<pid>/runs/<rid>")
def update_run(pid, rid):
    return _sources(lambda u: {"run": runs.update(u, pid, rid, _body())})


@research_api.post("/<pid>/runs/<rid>/remove")
def remove_run(pid, rid):
    def go(u):
        runs.remove(u, pid, rid)
        return {"ok": True}
    return _sources(go)


@research_api.get("/<pid>/runs/<rid>/chart.png")
def run_chart(pid, rid):
    user, err = _user()
    if err:
        return err
    try:
        p, r = runs.find(user["uid"], pid, rid)
    except projects.ProjectError as exc:
        return _err(exc)
    x = runs.public(p, r)["result"]
    if not x.get("chart"):
        return jsonify({"error": "This result has no chart."}), 404
    out = send_file(io.BytesIO(charts.png(x["chart"])), mimetype="image/png", as_attachment=request.args.get("save") == "1",
                    download_name=f"{'SIMULATED ' if x.get('simulated') else ''}{re.sub(r'[^A-Za-z0-9 _-]+', '', x['title'])[:60].strip() or 'chart'}.png")
    out.headers["Cache-Control"] = "private, max-age=600"
    return out


# ------------------------------------------------------------------ existing data from open libraries
@research_api.get("/<pid>/library")
def look_in_library(pid):
    def go(u):
        projects.owned(u["uid"], pid)
        _lookup_allowed(u)
        f = request.args.get("file")
        return {"preview": library.peek(request.args.get("doi"), f)} if f else {"dataset": library.public_look(library.look(request.args.get("doi")))}
    return _sources(go)


@research_api.post("/<pid>/library")
def add_from_library(pid):
    def go(u):
        projects.owned(u["uid"], pid)
        _lookup_allowed(u)
        return library.add(u, pid, _body().get("doi"), _body().get("file"))
    return _dataset(go, 201)


@research_api.get("/<pid>/world-bank")
def world_bank_options(pid):
    def go(u):
        projects.owned(u["uid"], pid)
        return library.world_bank_options()
    return _sources(go)


@research_api.post("/<pid>/world-bank")
def add_world_bank(pid):
    def go(u):
        projects.owned(u["uid"], pid)
        _lookup_allowed(u)
        return library.world_bank(u, pid, _body())
    return _dataset(go, 201)


# ------------------------------------------------------------------ the write-up
@research_api.get("/<pid>/writeup")
def get_writeup(pid):
    return _sources(lambda u: writeup.view(u["uid"], pid))


@research_api.post("/<pid>/writeup/<key>")
def save_writeup(pid, key):
    def go(u):
        b = _body()
        if "base" in b:                      # the writing area: one section at a time, and a short answer because it saves often
            r = writeup.save(u, pid, key[:30], b.get("text"), base=b.get("base") if isinstance(b.get("base"), int) else -1, by_hand=b.get("auto") is not True)
            return {"rev": r["revs"].get(key, 0), "at": r["at"].get(key)}
        writeup.save(u, pid, key[:30], b.get("text"), revision=b.get("revision"))
        return writeup.view(u["uid"], pid)
    return _sources(go)


@research_api.get("/<pid>/writeup-desk")
def writing_desk(pid):
    return _sources(lambda u: writeup.desk(u["uid"], pid, request.args.get("kind") or "proposal", request.args.get("style") or "apa"))


@research_api.post("/<pid>/writeup-cited")
def choose_cited(pid):
    def go(u):
        writeup.pick(u, pid, str(_body().get("key") or "")[:160], str(_body().get("source") or "")[:40])
        return {"ok": True}
    return _sources(go)


@research_api.post("/<pid>/writeup/<key>/mark")
def mark_writeup(pid, key):
    def go(u):
        writeup.mark(u, pid, key[:30], _body().get("finished"), _body().get("still_fits") is True)
        return {"ok": True}
    return _sources(go)


@research_api.get("/<pid>/writeup/<key>/materials")
def writeup_materials(pid, key):
    return _sources(lambda u: {"materials": writeup.materials(u["uid"], pid, key[:30])})


@research_api.get("/<pid>/writeup/<key>/earlier")
def earlier_writeup(pid, key):
    return _sources(lambda u: {"versions": writeup.earlier(u["uid"], pid, key[:30])})


def _pro_document(user, kind):
    if kind in writeup.PRO and not features.can(user, "data.thesis_pack"):
        return jsonify({"error": "The results chapter and full report come with Omixa Pro. The proposal and methodology are free.", "upgrade_required": True}), 402


@research_api.get("/<pid>/writeup-preview")
def preview_writeup(pid):
    user, err = _user()
    if err:
        return err
    kind = request.args.get("kind") or "proposal"
    return _pro_document(user, kind) or _sources(lambda u: writeup.preview(u["uid"], pid, kind, request.args.get("style") or "apa", request.args.get("all") == "1"))


@research_api.get("/<pid>/writeup.docx")
def download_writeup(pid):
    user, err = _user()
    if err:
        return err
    kind = request.args.get("kind") or "proposal"
    gate = _pro_document(user, kind)
    if gate:
        return gate
    try:
        data, p = writeup.to_docx(user["uid"], pid, kind, request.args.get("style") or "apa", request.args.getlist("leave")[:80], request.args.get("all") == "1")
    except projects.ProjectError as exc:
        return _err(exc)
    history.add(pid, user, "export", f"{writeup.KINDS[kind]} downloaded in Word")
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", p["title"])[:60].strip() or "project"
    return send_file(io.BytesIO(data), as_attachment=True, download_name=f"{writeup.KINDS[kind]} - {name}.docx",
                     mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


# ------------------------------------------------------------------ supervisor sharing and comments
@research_api.post("/<pid>/share")
def share(pid):
    user, err = _user()
    if err:
        return err
    try:
        return jsonify({"supervisor": projects.share(user["uid"], pid, _body().get("email"))}), 200
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.post("/<pid>/unshare")
def unshare(pid):
    user, err = _user()
    if err:
        return err
    try:
        projects.unshare(user["uid"], pid, str(_body().get("uid") or ""))
        return jsonify({"ok": True}), 200
    except projects.ProjectError as exc:
        return _err(exc)


@research_api.post("/<pid>/comments")
def comment(pid):
    user, err = _user()
    if err:
        return err
    try:
        return jsonify({"comment": projects.add_comment(user, pid, _body().get("text"))}), 201
    except projects.ProjectError as exc:
        return _err(exc)


# ------------------------------------------------------------------ expert help
@research_api.post("/<pid>/requests")
def new_request(pid):
    user, err = _user()
    if err:
        return err
    b = _body()
    try:
        deadline = None
        if b.get("deadline"):
            from datetime import datetime, timezone
            deadline = datetime.strptime(str(b["deadline"]), "%Y-%m-%d").replace(hour=23, minute=59, tzinfo=timezone.utc).timestamp()
        r = services.request(user, pid, str(b.get("service") or ""), b.get("details"), deadline, b.get("share_datasets") or [],
                             package=str(b.get("package") or "") or None)
        return jsonify({"request": services.public_view(r)}), 201
    except ValueError:
        return jsonify({"error": "Use a date like 2027-02-01."}), 400
    except (projects.ProjectError, services.ServiceError) as exc:
        return _err(exc)


def _request_action(rid, fn):
    user, err = _user()
    if err:
        return err
    try:
        return jsonify({"request": services.public_view(fn(user, rid[:40]))}), 200
    except services.ServiceError as exc:
        return _err(exc)


@research_api.post("/requests/<rid>/cancel")
def request_cancel(rid):
    return _request_action(rid, lambda u, r: services.cancel(u["uid"], r))


@research_api.post("/requests/<rid>/approve")
def request_approve(rid):
    return _request_action(rid, lambda u, r: services.approve(u["uid"], r))


@research_api.post("/requests/<rid>/changes")
def request_changes(rid):
    note = _body().get("note")
    return _request_action(rid, lambda u, r: services.ask_changes(u["uid"], r, note))


@research_api.post("/requests/<rid>/pay")
def request_pay(rid):
    user, err = _user()
    if err:
        return err
    from accounts import paystack
    if not paystack.payments_configured():
        return jsonify({"error": "Payments are not available yet."}), 503
    if not user.get("email"):
        return jsonify({"error": "Your account needs an email address to pay."}), 400
    try:
        out = services.start_payment(user, rid[:40], _client(), _base_url() + "/research/pay/return")
        return jsonify(out), 200
    except services.ServiceError as exc:
        return _err(exc)
    except Exception:
        logger.exception("Paystack initialize failed for research payment")
        return jsonify({"error": "Could not start the payment. Please try again."}), 502


@research_api.get("/requests/<rid>/files/<fid>")
def request_file(rid, fid):
    """The client and supervisors on the project download deliverables; the client also their own uploads."""
    user, err = _user()
    if err:
        return err
    try:
        r = services.get(rid[:40])
        _, role = projects.get_for(user["uid"], r["project"])
        data, f = services.file_bytes(r, fid[:40])
        if role != "owner" and f["kind"] != "deliverable":
            raise services.ServiceError("Not found.", 404)
    except (projects.ProjectError, services.ServiceError) as exc:
        return _err(exc)
    return send_file(io.BytesIO(data), as_attachment=True, download_name=f["name"])


@research_api.post("/requests/<rid>/files")
def request_upload(rid):
    """The client adds a brief or a draft (for example their chapters) to a request."""
    user, err = _user()
    if err:
        return err
    try:
        r = services.owned_request(user["uid"], rid[:40])
        if r["status"] in ("completed", "declined", "cancelled", "refunded"):
            raise services.ServiceError("This request is closed.")
        f = request.files.get("file")
        if not f:
            raise services.ServiceError("Choose a file.")
        out = services.add_file(user["uid"], r, "brief", f.filename or "file", f.read(25 * 1024 * 1024 + 1))
        return jsonify({"file": {k: out[k] for k in ("id", "name", "kind", "size", "at")}}), 201
    except services.ServiceError as exc:
        return _err(exc)


# ------------------------------------------------------------------ pages
@research_pages.get("/research")
def page_list():
    return render_template("research.html")


@research_pages.get("/research/<pid>")
def page_project(pid):
    return render_template("research_project.html", pid=pid[:40])


@research_pages.get("/research/pay/return")
def pay_return():
    """Paystack sends the browser here. Never trust the query string: verify with Paystack, then apply."""
    from accounts.store import get_store
    reference = (request.args.get("reference") or request.args.get("trxref") or "").strip()
    uid = auth.current_uid()
    store = get_store()
    rec = store.get_payment(reference) if reference and store else None
    if not uid or not rec or rec.get("uid") != uid or rec.get("kind") != "research":
        return redirect("/research?payment=unknown")
    try:
        r = services.get(rec["request"])
        data = _client().verify(reference)
    except Exception:
        return redirect("/research?payment=pending")
    if (data.get("metadata") or {}).get("uid") != uid:
        return redirect("/research?payment=unknown")
    if data.get("status") == "success":
        services.apply_payment(store, data)
        return redirect(f"/research/{r['project']}?payment=success")
    return redirect(f"/research/{r['project']}?payment=failed")
