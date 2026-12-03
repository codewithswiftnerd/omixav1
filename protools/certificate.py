"""Cleaning certificate (Omixa Pro): a one-page PDF a student can hand to a supervisor, or an NGO to a donor.

It states what Omixa did to the file (counts only, never cell values) and carries the SHA-256 fingerprint of the
cleaned file plus a certificate ID. Anyone can open getomixa.com/verify/<ID> and drop the file in: the browser
computes the fingerprint locally (the file is never uploaded) and compares it with the record, so an edit made after
cleaning is detected.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import io
import secrets
import time

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

INDIGO = colors.HexColor("#381593")
VIOLET = colors.HexColor("#a554f7")
INK = colors.HexColor("#0e0524")
MUTE = colors.HexColor("#5d5674")
GREEN = colors.HexColor("#1c8a5a")
TINT = colors.HexColor("#f4eefd")


def new_id() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"OMX-{raw[:4]}-{raw[4:]}"


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def record(cert_id: str, data: bytes, file_name: str, job: dict, plain: dict | None, columns: int, owner_hash: str) -> dict:
    plain = plain or {}
    return {"cert_id": cert_id, "sha256": fingerprint(data), "file_name": file_name, "rows_in": job.get("rows_in"),
            "rows_out": job.get("rows_out"), "columns": columns,
            "score_before": plain.get("before", job.get("quality_score_before")),
            "score_after": plain.get("after", job.get("quality_score_after")),
            "fixed": [x.get("text") for x in plain.get("fixed", [])][:12],
            "left": [x.get("text") for x in plain.get("left", [])][:8],
            "owner_hash": owner_hash, "created_at": time.time()}


def build_pdf(rec: dict, verify_url: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.setTitle(f"Omixa cleaning certificate {rec['cert_id']}")
    # band
    c.setFillColor(INDIGO)
    c.rect(0, h - 62 * mm, w, 62 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(20 * mm, h - 18 * mm, "OMIXA")
    c.setFont("Helvetica-Bold", 26)
    c.drawString(20 * mm, h - 34 * mm, "Data Cleaning Certificate")
    c.setFont("Helvetica", 11)
    c.drawString(20 * mm, h - 43 * mm, f"Certificate ID  {rec['cert_id']}")
    issued = _dt.datetime.fromtimestamp(rec["created_at"]).strftime("%d %B %Y, %H:%M")
    c.drawString(20 * mm, h - 50 * mm, f"Issued  {issued}")
    # file block
    y = h - 78 * mm
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(20 * mm, y, "File")
    c.setFont("Helvetica", 11)
    c.drawString(55 * mm, y, str(rec.get("file_name") or "dataset")[:70])
    y -= 7 * mm
    c.setFont("Helvetica-Bold", 12)
    c.drawString(20 * mm, y, "Rows")
    c.setFont("Helvetica", 11)
    c.drawString(55 * mm, y, f"{rec.get('rows_in')} uploaded, {rec.get('rows_out')} after cleaning · {rec.get('columns')} columns")
    # score tiles
    y -= 18 * mm
    for i, (label, val) in enumerate((("Data health before", rec.get("score_before")), ("Data health after", rec.get("score_after")))):
        x = 20 * mm + i * 88 * mm
        c.setFillColor(TINT)
        c.roundRect(x, y - 6 * mm, 82 * mm, 22 * mm, 4 * mm, stroke=0, fill=1)
        c.setFillColor(MUTE)
        c.setFont("Helvetica", 9)
        c.drawString(x + 6 * mm, y + 10 * mm, label.upper())
        c.setFillColor(INDIGO if i else INK)
        c.setFont("Helvetica-Bold", 22)
        c.drawString(x + 6 * mm, y - 1 * mm, f"{val if val is not None else '-'} / 100")
    # what was fixed
    y -= 22 * mm
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(20 * mm, y, "What Omixa fixed")
    c.setFont("Helvetica", 10.5)
    y -= 7 * mm
    for line in rec.get("fixed") or ["No automatic changes were needed."]:
        c.setStrokeColor(GREEN)
        c.setLineWidth(1.6)
        p = c.beginPath()
        p.moveTo(21.5 * mm, y + 1.3 * mm)
        p.lineTo(22.6 * mm, y + 0.2 * mm)
        p.lineTo(24.6 * mm, y + 2.6 * mm)
        c.drawPath(p, stroke=1, fill=0)
        c.setFillColor(INK)
        c.drawString(28 * mm, y, str(line)[:95])
        y -= 6 * mm
    if rec.get("left"):
        y -= 4 * mm
        c.setFont("Helvetica-Bold", 13)
        c.drawString(20 * mm, y, "Left for a person to decide (not changed by Omixa)")
        c.setFont("Helvetica", 10.5)
        y -= 7 * mm
        for line in rec["left"]:
            c.setFillColor(MUTE)
            c.drawString(22 * mm, y, "•")
            c.setFillColor(INK)
            c.drawString(28 * mm, y, str(line)[:95])
            y -= 6 * mm
    # promises
    y -= 6 * mm
    c.setFont("Helvetica-Oblique", 9.5)
    c.setFillColor(MUTE)
    for line in ("Omixa only applies rule-based fixes. It never invents values or guesses unclear answers, and the original",
                 "file was not modified. This certificate lists counts only; it contains none of the data itself."):
        c.drawString(20 * mm, y, line)
        y -= 5 * mm
    # fingerprint + QR
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(20 * mm, 52 * mm, "Fingerprint of the cleaned file (SHA-256)")
    c.setFont("Courier", 8.6)
    c.drawString(20 * mm, 46 * mm, rec["sha256"][:32])
    c.drawString(20 * mm, 41 * mm, rec["sha256"][32:])
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, 32 * mm, "Check it: open the link (or scan the code) and drop in the file.")
    c.setFillColor(INDIGO)
    c.drawString(20 * mm, 26 * mm, verify_url)
    qr = QrCodeWidget(verify_url)
    b = qr.getBounds()
    size = 34 * mm
    d = Drawing(size, size, transform=[size / (b[2] - b[0]), 0, 0, size / (b[3] - b[1]), 0, 0])
    d.add(qr)
    renderPDF.draw(d, c, w - 20 * mm - size, 22 * mm)
    c.setFillColor(VIOLET)
    c.rect(0, 0, w, 6 * mm, stroke=0, fill=1)
    c.showPage()
    c.save()
    return buf.getvalue()
