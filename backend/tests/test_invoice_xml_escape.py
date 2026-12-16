"""Security regression tests for ReportLab markup escaping in PDF invoices (Issue #130)."""

from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import pdfplumber

from app.models.order import OrderStatus
from app.services.invoice_generator import InvoiceGenerator


def test_invoice_pdf_escapes_user_controlled_xml_markup():
    malicious_name = '<a href="https://evil.example">Farmer</a> & Co'
    malicious_address = 'Plot 1 <font color="red">ALERT</font> & Lane <unclosed'
    malicious_product = 'Banana & <b>Special</b>'

    order = SimpleNamespace(
        id=42,
        buyer_id=7,
        farmer_id=3,
        product_name=malicious_product,
        quantity=12.5,
        unit="kg & box",
        price_per_unit=Decimal("45.00"),
        total_amount=Decimal("562.50"),
        delivery_address=malicious_address,
        status=OrderStatus.CONFIRMED,
        created_at=datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
        confirmed_at=datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc),
    )
    farmer = SimpleNamespace(full_name=malicious_name, phone_number="+919999900001")
    buyer = SimpleNamespace(full_name='Buyer <script>x</script>', phone_number="+919999900002")

    pdf_bytes = InvoiceGenerator.generate_order_invoice_pdf(order=order, buyer=buyer, farmer=farmer)
    assert pdf_bytes.startswith(b"%PDF-")

    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        extracted = "\n".join(page.extract_text() or "" for page in pdf.pages)

    assert '<a href="https://evil.example">Farmer</a> & Co' in extracted
    assert '<font color="red">ALERT</font>' in extracted
    assert 'Banana & <b>Special</b>' in extracted
    assert 'Buyer <script>x</script>' in extracted
    assert 'kg & box' in extracted
