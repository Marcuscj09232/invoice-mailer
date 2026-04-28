# Invoice Mailer

A Python script that reads job data from a CSV file, generates branded PDF invoices using ReportLab, and emails them to clients via SMTP.

## Features

- Reads job data from a simple CSV file
- Generates a professional single-page PDF invoice per job (company header, itemized table, tax calculation, payment instructions)
- Sends each invoice as an HTML email with the PDF attached
- CLI flags for dry-runs, single-job processing, and custom paths

## Requirements

```
pip install reportlab pdfplumber
```

Python 3.10+ is required for the `str | None` type hint syntax.

## Project Structure

```
invoice-mailer/
├── invoice_mailer.py       # Main script
├── jobs.csv                # Sample job data
├── test_invoice_mailer.py  # Test suite (23 tests)
└── invoices/               # Generated PDFs land here (git-ignored)
```

## CSV Format

| Column | Description | Example |
|---|---|---|
| `job_id` | Unique invoice number | `INV-001` |
| `client_name` | Full client name | `Sophia Martinez` |
| `client_email` | Recipient email address | `sophia@example.com` |
| `service_description` | Line item description | `HVAC System Tune-Up` |
| `amount` | Pre-tax amount (USD) | `185.00` |
| `date` | Service date (`YYYY-MM-DD`) | `2026-04-10` |
| `tax_rate` | Decimal tax rate (optional, default `0.08`) | `0.08` |

## Configuration

Edit the `COMPANY` and `SMTP_CONFIG` blocks at the top of `invoice_mailer.py`, or set environment variables:

```bash
export SMTP_HOST=smtp.gmail.com
export SMTP_PORT=587
export SMTP_USER=you@gmail.com
export SMTP_PASS=your_16_char_app_password   # Gmail App Password
export SMTP_FROM=billing@yourcompany.com
```

> **Gmail users:** enable 2FA and generate an [App Password](https://myaccount.google.com/apppasswords). Do **not** use your regular Gmail password.

## Usage

```bash
# Generate PDFs and send all invoices
python3 invoice_mailer.py

# Generate PDFs only — no email sent
python3 invoice_mailer.py --dry-run

# Process a single job by ID
python3 invoice_mailer.py --job INV-002

# Use a different CSV or output directory
python3 invoice_mailer.py --csv /path/to/jobs.csv --out-dir /path/to/pdfs
```

Generated PDFs are saved to `./invoices/` (e.g. `invoices/Invoice_INV-001.pdf`).

## Running Tests

```bash
python3 test_invoice_mailer.py
```

The suite covers CSV loading, PDF generation, tax math, and SMTP sending (mocked) — 23 tests total.

```
Ran 23 tests in 0.09s
OK
```

## Invoice Preview

Each PDF includes:

- **Header** — company name, address, and contact info alongside a large "INVOICE" heading
- **Meta block** — invoice number, date, due date (net 30), and UNPAID status
- **Bill To** — client name and email
- **Line items table** — description, quantity, unit price, subtotal, tax, and bold total-due row
- **Payment instructions** — due date reminder and accepted payment methods
- **Footer** — company contact details

## License

MIT
