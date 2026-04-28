"""
Invoice Mailer
--------------
Reads job data from jobs.csv, generates a PDF invoice per row using ReportLab,
and emails each one via SMTP.

Usage:
    python invoice_mailer.py                  # generate + send all invoices
    python invoice_mailer.py --dry-run        # generate PDFs only, no email
    python invoice_mailer.py --job INV-002    # process a single job_id

Dependencies:
    pip install reportlab
"""

import argparse
import csv
import os
import smtplib
import sys
from datetime import datetime
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)

# ---------------------------------------------------------------------------
# Configuration – edit or move these to environment variables / a .env file
# ---------------------------------------------------------------------------

COMPANY = {
    "name":    "Kaeranai Home Services",
    "address": "1234 Maple Street, Suite 5\nAustin, TX 78701",
    "phone":   "(512) 555-0192",
    "email":   "billing@kaeranai.com",
    "website":  "www.kaeranai.com",
}

SMTP_CONFIG = {
    "host":     os.getenv("SMTP_HOST", "smtp.gmail.com"),
    "port":     int(os.getenv("SMTP_PORT", 587)),
    "username": os.getenv("SMTP_USER", "your@gmail.com"),
    "password": os.getenv("SMTP_PASS", "your_app_password"),
    "from":     os.getenv("SMTP_FROM", "billing@kaeranai.com"),
}

CSV_PATH    = Path(__file__).parent / "jobs.csv"
OUTPUT_DIR  = Path(__file__).parent / "invoices"

# ---------------------------------------------------------------------------
# PDF generation
# ---------------------------------------------------------------------------

BRAND_BLUE  = colors.HexColor("#1A3C5E")
BRAND_LIGHT = colors.HexColor("#E8F0F8")
GRAY_LINE   = colors.HexColor("#CCCCCC")


def _styles():
    base = getSampleStyleSheet()
    return {
        "company":  ParagraphStyle("company",  fontSize=20, textColor=BRAND_BLUE,
                                    fontName="Helvetica-Bold", spaceAfter=2),
        "address":  ParagraphStyle("address",  fontSize=9,  textColor=colors.grey,
                                    fontName="Helvetica",     leading=14),
        "heading":  ParagraphStyle("heading",  fontSize=26, textColor=BRAND_BLUE,
                                    fontName="Helvetica-Bold"),
        "label":    ParagraphStyle("label",    fontSize=8,  textColor=colors.grey,
                                    fontName="Helvetica-Bold", spaceAfter=1),
        "value":    ParagraphStyle("value",    fontSize=10, textColor=colors.black,
                                    fontName="Helvetica"),
        "footer":   ParagraphStyle("footer",   fontSize=8,  textColor=colors.grey,
                                    fontName="Helvetica",     alignment=1),
        "normal":   base["Normal"],
    }


def generate_invoice_pdf(job: dict) -> bytes:
    """Return the raw PDF bytes for a single job dict."""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )

    styles = _styles()
    W = letter[0] - 1.5 * inch   # usable width
    story = []

    # ── Header: company left, INVOICE right ──────────────────────────────
    header_data = [[
        [Paragraph(COMPANY["name"], styles["company"]),
         Paragraph(COMPANY["address"].replace("\n", "<br/>"), styles["address"]),
         Paragraph(COMPANY["phone"] + " | " + COMPANY["email"], styles["address"])],
        Paragraph("INVOICE", styles["heading"]),
    ]]
    header_table = Table(header_data, colWidths=[W * 0.6, W * 0.4])
    header_table.setStyle(TableStyle([
        ("VALIGN",       (0, 0), (-1, -1), "TOP"),
        ("ALIGN",        (1, 0), (1, 0),   "RIGHT"),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 6),
    ]))
    story.append(header_table)
    story.append(HRFlowable(width="100%", thickness=2, color=BRAND_BLUE, spaceAfter=12))

    # ── Meta: job id / date / due date ───────────────────────────────────
    invoice_date = datetime.strptime(job["date"], "%Y-%m-%d")
    due_date     = invoice_date.replace(day=min(invoice_date.day + 30, 28))

    meta_data = [[
        [Paragraph("INVOICE #",   styles["label"]),
         Paragraph(job["job_id"], styles["value"])],
        [Paragraph("DATE",                            styles["label"]),
         Paragraph(invoice_date.strftime("%B %d, %Y"), styles["value"])],
        [Paragraph("DUE DATE",                       styles["label"]),
         Paragraph(due_date.strftime("%B %d, %Y"),   styles["value"])],
        [Paragraph("STATUS",    styles["label"]),
         Paragraph("UNPAID",    ParagraphStyle("unpaid", fontSize=10,
                                               textColor=colors.HexColor("#CC3333"),
                                               fontName="Helvetica-Bold"))],
    ]]
    meta_table = Table(meta_data, colWidths=[W / 4] * 4)
    meta_table.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, -1), BRAND_LIGHT),
        ("ROUNDEDCORNERS", (0, 0), (-1, -1), [4]),
        ("TOPPADDING",   (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 8),
        ("LEFTPADDING",  (0, 0), (-1, -1), 10),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 18))

    # ── Bill to ──────────────────────────────────────────────────────────
    story.append(Paragraph("BILL TO", styles["label"]))
    story.append(Paragraph(job["client_name"],  styles["value"]))
    story.append(Paragraph(job["client_email"], styles["address"]))
    story.append(Spacer(1, 18))

    # ── Line items table ─────────────────────────────────────────────────
    amount     = float(job["amount"])
    tax_rate   = float(job.get("tax_rate", 0.08))
    tax        = round(amount * tax_rate, 2)
    total      = round(amount + tax, 2)

    item_header = ["#", "Description", "Qty", "Unit Price", "Amount"]
    item_row    = ["1", job["service_description"], "1",
                   f"${amount:,.2f}", f"${amount:,.2f}"]

    subtotal_rows = [
        ["", "", "", "Subtotal", f"${amount:,.2f}"],
        ["", "", "", f"Tax ({tax_rate:.0%})",  f"${tax:,.2f}"],
        ["", "", "", "TOTAL DUE", f"${total:,.2f}"],
    ]

    col_w = [0.35 * inch, W - 2.55 * inch, 0.6 * inch, 1.1 * inch, 1.1 * inch]
    items_table = Table(
        [item_header, item_row] + subtotal_rows,
        colWidths=col_w,
        repeatRows=1,
    )
    items_table.setStyle(TableStyle([
        # Header row
        ("BACKGROUND",   (0, 0), (-1, 0), BRAND_BLUE),
        ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
        ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, 0), 9),
        ("ALIGN",        (0, 0), (-1, 0), "CENTER"),
        ("TOPPADDING",   (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING",(0, 0), (-1, 0), 7),
        # Data row
        ("FONTNAME",     (0, 1), (-1, 1), "Helvetica"),
        ("FONTSIZE",     (0, 1), (-1, 1), 9),
        ("TOPPADDING",   (0, 1), (-1, 1), 6),
        ("BOTTOMPADDING",(0, 1), (-1, 1), 6),
        ("BACKGROUND",   (0, 1), (-1, 1), colors.white),
        ("LINEBELOW",    (0, 1), (-1, 1), 0.5, GRAY_LINE),
        # Subtotal / tax rows
        ("ALIGN",        (-2, 2), (-1, -1), "RIGHT"),
        ("FONTNAME",     (-2, 2), (-1, -2), "Helvetica"),
        ("FONTSIZE",     (-2, 2), (-1, -1), 9),
        ("TOPPADDING",   (-2, 2), (-1, -1), 4),
        ("BOTTOMPADDING",(-2, 2), (-1, -1), 4),
        # Total row highlight
        ("BACKGROUND",   (0, -1), (-1, -1), BRAND_BLUE),
        ("TEXTCOLOR",    (0, -1), (-1, -1), colors.white),
        ("FONTNAME",     (-2, -1), (-1, -1), "Helvetica-Bold"),
        ("TOPPADDING",   (0, -1), (-1, -1), 7),
        ("BOTTOMPADDING",(0, -1), (-1, -1), 7),
        ("LINEABOVE",    (0, -1), (-1, -1), 1, BRAND_BLUE),
    ]))
    story.append(items_table)
    story.append(Spacer(1, 24))

    # ── Payment instructions ──────────────────────────────────────────────
    story.append(HRFlowable(width="100%", thickness=0.5, color=GRAY_LINE, spaceAfter=8))
    story.append(Paragraph("Payment Instructions", styles["label"]))
    story.append(Paragraph(
        f"Please make payment by <b>{due_date.strftime('%B %d, %Y')}</b>. "
        "Accepted methods: bank transfer, credit card, or check payable to "
        f"<i>{COMPANY['name']}</i>. Reference invoice #{job['job_id']} on your payment.",
        ParagraphStyle("note", fontSize=9, fontName="Helvetica", leading=14,
                       textColor=colors.HexColor("#444444"))
    ))
    story.append(Spacer(1, 24))

    # ── Footer ────────────────────────────────────────────────────────────
    story.append(HRFlowable(width="100%", thickness=0.5, color=GRAY_LINE, spaceAfter=6))
    story.append(Paragraph(
        f"{COMPANY['name']}  •  {COMPANY['address'].replace(chr(10), ', ')}"
        f"  •  {COMPANY['website']}",
        styles["footer"]
    ))
    story.append(Paragraph("Thank you for your business!", styles["footer"]))

    doc.build(story)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Email sending
# ---------------------------------------------------------------------------

def send_invoice_email(job: dict, pdf_bytes: bytes, cfg: dict = SMTP_CONFIG) -> None:
    """Attach the PDF to an email and send it via SMTP."""
    client_name  = job["client_name"]
    client_email = job["client_email"]
    job_id       = job["job_id"]
    amount       = float(job["amount"])
    tax          = round(amount * float(job.get("tax_rate", 0.08)), 2)
    total        = round(amount + tax, 2)

    msg = MIMEMultipart("mixed")
    msg["Subject"] = f"Invoice {job_id} from {COMPANY['name']}"
    msg["From"]    = f"{COMPANY['name']} <{cfg['from']}>"
    msg["To"]      = client_email

    body_html = f"""\
<html><body style="font-family:Arial,sans-serif;color:#333;max-width:600px">
  <h2 style="color:#1A3C5E">{COMPANY['name']}</h2>
  <p>Hi {client_name.split()[0]},</p>
  <p>Thank you for choosing us! Please find your invoice <strong>{job_id}</strong>
     attached to this email.</p>
  <table style="border-collapse:collapse;width:100%;margin:16px 0">
    <tr style="background:#E8F0F8">
      <td style="padding:8px 12px"><strong>Service</strong></td>
      <td style="padding:8px 12px">{job['service_description']}</td>
    </tr>
    <tr>
      <td style="padding:8px 12px"><strong>Subtotal</strong></td>
      <td style="padding:8px 12px">${amount:,.2f}</td>
    </tr>
    <tr style="background:#E8F0F8">
      <td style="padding:8px 12px"><strong>Tax</strong></td>
      <td style="padding:8px 12px">${tax:,.2f}</td>
    </tr>
    <tr style="background:#1A3C5E;color:white">
      <td style="padding:10px 12px"><strong>Total Due</strong></td>
      <td style="padding:10px 12px"><strong>${total:,.2f}</strong></td>
    </tr>
  </table>
  <p>Questions? Reply to this email or call us at {COMPANY['phone']}.</p>
  <p style="color:#888;font-size:12px">{COMPANY['name']} &bull;
     {COMPANY['address'].replace(chr(10), ', ')}</p>
</body></html>"""

    msg.attach(MIMEText(body_html, "html"))

    attachment = MIMEBase("application", "pdf")
    attachment.set_payload(pdf_bytes)
    encoders.encode_base64(attachment)
    attachment.add_header(
        "Content-Disposition",
        f'attachment; filename="Invoice_{job_id}.pdf"',
    )
    msg.attach(attachment)

    with smtplib.SMTP(cfg["host"], cfg["port"]) as server:
        server.ehlo()
        server.starttls()
        server.login(cfg["username"], cfg["password"])
        server.sendmail(cfg["from"], [client_email], msg.as_string())

    print(f"  [email] Sent to {client_email}")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def load_jobs(csv_path: Path, filter_id: str | None = None) -> list[dict]:
    with open(csv_path, newline="", encoding="utf-8") as f:
        jobs = list(csv.DictReader(f))
    # Normalize whitespace in all fields
    jobs = [{k.strip(): v.strip() for k, v in row.items()} for row in jobs]
    if filter_id:
        jobs = [j for j in jobs if j["job_id"] == filter_id]
        if not jobs:
            sys.exit(f"Error: job_id '{filter_id}' not found in {csv_path}")
    return jobs


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and email PDF invoices.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Generate PDFs but do not send emails.")
    parser.add_argument("--job", metavar="JOB_ID",
                        help="Process only this job_id.")
    parser.add_argument("--csv", default=str(CSV_PATH),
                        help=f"Path to CSV file (default: {CSV_PATH})")
    parser.add_argument("--out-dir", default=str(OUTPUT_DIR),
                        help=f"Directory to save PDFs (default: {OUTPUT_DIR})")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    jobs = load_jobs(Path(args.csv), args.job)
    print(f"Processing {len(jobs)} invoice(s)...\n")

    for job in jobs:
        job_id = job["job_id"]
        print(f"[{job_id}] {job['client_name']} – {job['service_description']}")

        pdf_bytes  = generate_invoice_pdf(job)
        pdf_path   = out_dir / f"Invoice_{job_id}.pdf"
        pdf_path.write_bytes(pdf_bytes)
        print(f"  [pdf]   Saved → {pdf_path}")

        if not args.dry_run:
            try:
                send_invoice_email(job, pdf_bytes)
            except Exception as exc:
                print(f"  [email] FAILED: {exc}")
        else:
            print("  [email] Skipped (--dry-run)")

    print(f"\nDone. PDFs are in: {out_dir}/")


if __name__ == "__main__":
    main()
