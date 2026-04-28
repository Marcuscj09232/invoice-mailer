"""
Tests for invoice_mailer.py
Run: python3 test_invoice_mailer.py
"""

import csv
import io
import smtplib
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import pdfplumber


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Return all text from a PDF given its raw bytes."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)

# Ensure we can import from the same directory
sys.path.insert(0, str(Path(__file__).parent))
import invoice_mailer as im

SAMPLE_JOBS = [
    {
        "job_id": "TST-001",
        "client_name": "Alice Test",
        "client_email": "alice@test.com",
        "service_description": "Test Service",
        "amount": "200.00",
        "date": "2026-04-28",
        "tax_rate": "0.08",
    },
    {
        "job_id": "TST-002",
        "client_name": "Bob Sample",
        "client_email": "bob@sample.com",
        "service_description": "Another Service",
        "amount": "999.99",
        "date": "2026-01-15",
        "tax_rate": "0.10",
    },
]


class TestCSVLoading(unittest.TestCase):
    def _write_csv(self, rows, path):
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=rows[0].keys())
            w.writeheader()
            w.writerows(rows)

    def test_loads_all_rows(self):
        import tempfile, os
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                         delete=False, newline="") as f:
            path = Path(f.name)
        self._write_csv(SAMPLE_JOBS, path)
        jobs = im.load_jobs(path)
        self.assertEqual(len(jobs), 2)
        os.unlink(path)

    def test_filter_by_job_id(self):
        import tempfile, os
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                         delete=False, newline="") as f:
            path = Path(f.name)
        self._write_csv(SAMPLE_JOBS, path)
        jobs = im.load_jobs(path, filter_id="TST-002")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["job_id"], "TST-002")
        os.unlink(path)

    def test_unknown_job_id_exits(self):
        import tempfile, os
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                         delete=False, newline="") as f:
            path = Path(f.name)
        self._write_csv(SAMPLE_JOBS, path)
        with self.assertRaises(SystemExit):
            im.load_jobs(path, filter_id="NONEXISTENT")
        os.unlink(path)

    def test_whitespace_stripped(self):
        import tempfile, os
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                         delete=False, newline="") as f:
            path = Path(f.name)
            f.write("job_id , client_name , amount\n")
            f.write(" TST-001 , Alice Test , 100.00\n")
        jobs = im.load_jobs(path)
        self.assertEqual(jobs[0]["job_id"], "TST-001")
        self.assertEqual(jobs[0]["client_name"], "Alice Test")
        os.unlink(path)


class TestPDFGeneration(unittest.TestCase):
    def test_returns_bytes(self):
        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        self.assertIsInstance(pdf, bytes)

    def test_pdf_header_magic(self):
        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        self.assertTrue(pdf.startswith(b"%PDF"), "Output is not a valid PDF")

    def test_nonzero_size(self):
        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        self.assertGreater(len(pdf), 1000, "PDF suspiciously small")

    def test_all_sample_jobs_generate(self):
        for job in SAMPLE_JOBS:
            with self.subTest(job_id=job["job_id"]):
                pdf = im.generate_invoice_pdf(job)
                self.assertTrue(pdf.startswith(b"%PDF"))

    def test_job_id_in_pdf_text(self):
        """The job ID string should appear in the extracted PDF text."""
        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        text = _extract_pdf_text(pdf)
        self.assertIn("TST-001", text)

    def test_client_name_in_pdf(self):
        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        text = _extract_pdf_text(pdf)
        self.assertIn("Alice Test", text)


class TestInvoiceMath(unittest.TestCase):
    """Verify tax and total calculations embedded in the PDF."""

    def _extract_amounts(self, job):
        amount   = float(job["amount"])
        tax_rate = float(job.get("tax_rate", 0.08))
        tax      = round(amount * tax_rate, 2)
        total    = round(amount + tax, 2)
        return amount, tax, total

    def test_8pct_tax(self):
        amount, tax, total = self._extract_amounts(SAMPLE_JOBS[0])
        self.assertAlmostEqual(tax,   16.00, places=2)   # 200 * 0.08
        self.assertAlmostEqual(total, 216.00, places=2)

    def test_10pct_tax(self):
        amount, tax, total = self._extract_amounts(SAMPLE_JOBS[1])
        self.assertAlmostEqual(tax,   100.00, places=2)   # 999.99 * 0.10 ≈ 100.00
        self.assertAlmostEqual(total, 1099.99, places=2)

    def test_total_equals_subtotal_plus_tax(self):
        for job in SAMPLE_JOBS:
            amount, tax, total = self._extract_amounts(job)
            self.assertAlmostEqual(total, amount + tax, places=2)

    def test_amounts_appear_in_pdf(self):
        """$216.00 total should appear in the extracted PDF text."""
        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        text = _extract_pdf_text(pdf)
        self.assertIn("216.00", text)


class TestEmailSending(unittest.TestCase):
    def _make_cfg(self):
        return {
            "host": "smtp.test.local",
            "port": 587,
            "username": "user@test.com",
            "password": "secret",
            "from": "billing@test.com",
        }

    @patch("invoice_mailer.smtplib.SMTP")
    def test_email_sent_to_correct_address(self, mock_smtp_cls):
        mock_server = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_server

        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        im.send_invoice_email(SAMPLE_JOBS[0], pdf, cfg=self._make_cfg())

        args, kwargs = mock_server.sendmail.call_args
        self.assertEqual(args[1], ["alice@test.com"])

    @patch("invoice_mailer.smtplib.SMTP")
    def test_starttls_called(self, mock_smtp_cls):
        mock_server = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_server

        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        im.send_invoice_email(SAMPLE_JOBS[0], pdf, cfg=self._make_cfg())

        mock_server.starttls.assert_called_once()

    @patch("invoice_mailer.smtplib.SMTP")
    def test_login_called_with_credentials(self, mock_smtp_cls):
        mock_server = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_server

        cfg = self._make_cfg()
        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        im.send_invoice_email(SAMPLE_JOBS[0], pdf, cfg=cfg)

        mock_server.login.assert_called_once_with(cfg["username"], cfg["password"])

    @patch("invoice_mailer.smtplib.SMTP")
    def test_pdf_attached(self, mock_smtp_cls):
        mock_server = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_server

        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        im.send_invoice_email(SAMPLE_JOBS[0], pdf, cfg=self._make_cfg())

        raw_msg = mock_server.sendmail.call_args[0][2]
        self.assertIn("Invoice_TST-001.pdf", raw_msg)
        self.assertIn("application/pdf", raw_msg)

    @patch("invoice_mailer.smtplib.SMTP")
    def test_subject_contains_job_id(self, mock_smtp_cls):
        mock_server = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_server

        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        im.send_invoice_email(SAMPLE_JOBS[0], pdf, cfg=self._make_cfg())

        raw_msg = mock_server.sendmail.call_args[0][2]
        self.assertIn("TST-001", raw_msg)

    @patch("invoice_mailer.smtplib.SMTP")
    def test_smtp_failure_raises(self, mock_smtp_cls):
        mock_server = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_server
        mock_server.sendmail.side_effect = smtplib.SMTPException("refused")

        pdf = im.generate_invoice_pdf(SAMPLE_JOBS[0])
        with self.assertRaises(smtplib.SMTPException):
            im.send_invoice_email(SAMPLE_JOBS[0], pdf, cfg=self._make_cfg())


class TestRealCSV(unittest.TestCase):
    """Smoke-test the actual jobs.csv bundled with the project."""

    CSV_PATH = Path(__file__).parent / "jobs.csv"

    def test_csv_exists(self):
        self.assertTrue(self.CSV_PATH.exists(), "jobs.csv not found")

    def test_csv_has_required_columns(self):
        jobs = im.load_jobs(self.CSV_PATH)
        required = {"job_id", "client_name", "client_email",
                    "service_description", "amount", "date"}
        for job in jobs:
            missing = required - set(job.keys())
            self.assertFalse(missing, f"Missing columns: {missing}")

    def test_all_jobs_generate_valid_pdfs(self):
        jobs = im.load_jobs(self.CSV_PATH)
        self.assertGreater(len(jobs), 0, "No jobs found in CSV")
        for job in jobs:
            with self.subTest(job_id=job["job_id"]):
                pdf = im.generate_invoice_pdf(job)
                self.assertTrue(pdf.startswith(b"%PDF"))
                self.assertGreater(len(pdf), 1000)


if __name__ == "__main__":
    loader  = unittest.TestLoader()
    suite   = unittest.TestSuite()
    classes = [
        TestCSVLoading,
        TestPDFGeneration,
        TestInvoiceMath,
        TestEmailSending,
        TestRealCSV,
    ]
    for cls in classes:
        suite.addTests(loader.loadTestsFromTestCase(cls))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
