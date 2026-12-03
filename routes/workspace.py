from flask import Blueprint, render_template

from config import Config

workspace_bp = Blueprint("workspace", __name__)


@workspace_bp.get("/clean")
def index():
    from routes.pages import product_facts
    return render_template("clean.html", **product_facts())
