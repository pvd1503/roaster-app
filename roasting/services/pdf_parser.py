"""
PDF Parser for Store Purchase Orders (PO).
Parses PDFs from the EHB SCM system using pdfplumber.
"""
import re
from datetime import datetime

import pdfplumber


def parse_store_orders_pdf(file_path):
    """
    Parse a PDF file containing one or more store POs.
    Each page = 1 PO.

    Returns a list of dicts:
    [
        {
            'po_code': 'PO00000138',
            'store_name': 'EHB - Training',
            'store_code': 'XVW668DL1RBZ',
            'store_phone': '0911788268',
            'store_address': 'Hồ Chí Minh',
            'order_date': date(2026, 1, 5),
            'expected_date': date(2026, 1, 6),
            'reference_code': 'RO00000089',
            'note': '---',
            'items': [
                {
                    'item_code': 'E110100842',
                    'item_name': 'Nội bộ_Blend Milk Base_1kg',
                    'unit': 'Kg',
                    'quantity': 10.0,
                    'note': 'thi lvl 3',
                },
            ]
        },
    ]
    """
    results = []

    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ''
            tables = page.extract_tables() or []

            if not text.strip():
                continue

            order = _parse_page_text(text)

            # Parse table items
            if tables:
                order['items'] = _parse_table(tables[0])
            else:
                order['items'] = []

            # Skip pages with no PO code
            if order.get('po_code'):
                results.append(order)

    return results


def _parse_page_text(text):
    """Extract header fields from page text."""
    order = {
        'po_code': '',
        'store_name': '',
        'store_code': '',
        'store_phone': '',
        'store_address': '',
        'order_date': None,
        'expected_date': None,
        'reference_code': '',
        'note': '',
    }

    # PO code: "Số: PO00000138"
    m = re.search(r'Số:\s*(PO\d+)', text)
    if m:
        order['po_code'] = m.group(1)

    # Store name & code: "Kho yêu cầu: CODE - NAME"
    m = re.search(r'Kho yêu cầu:\s*(\S+)\s*-\s*(.+?)(?:\s+Số điện thoại:)', text)
    if m:
        order['store_code'] = m.group(1).strip()
        order['store_name'] = m.group(2).strip()

    # Store phone (first occurrence after "Kho yêu cầu")
    phones = re.findall(r'Số điện thoại:\s*(\S+)', text)
    if phones:
        order['store_phone'] = phones[0]

    # Store address: "Địa chỉ: ..."
    m = re.search(r'Địa chỉ:\s*(.+?)(?:\s+T/G muốn nhận:)', text, re.DOTALL)
    if m:
        order['store_address'] = m.group(1).strip()

    # Order date: "Ngày tạo: 05/01/2026 13:22"
    m = re.search(r'Ngày tạo:\s*(\d{2}/\d{2}/\d{4})', text)
    if m:
        try:
            order['order_date'] = datetime.strptime(
                m.group(1), '%d/%m/%Y').date()
        except ValueError:
            pass

    # Expected date: "T/G muốn nhận: 06/01/2026 11:00"
    m = re.search(r'T/G muốn nhận:\s*(\d{2}/\d{2}/\d{4})', text)
    if m:
        try:
            order['expected_date'] = datetime.strptime(
                m.group(1), '%d/%m/%Y').date()
        except ValueError:
            pass

    # Reference: "Tham chiếu: RO00000089"
    m = re.search(r'Tham chiếu:\s*(\S+)', text)
    if m:
        order['reference_code'] = m.group(1)

    # Note: "Ghi chú: ..."
    m = re.search(r'Ghi chú:\s*(.+?)(?:\n|Số lượng)', text, re.DOTALL)
    if m:
        note = m.group(1).strip()
        if note != '---':
            order['note'] = note
        else:
            order['note'] = ''

    return order


def _parse_table(table):
    """Parse items table from pdfplumber extract_tables()."""
    items = []
    if not table or len(table) < 3:
        return items

    # Table structure:
    # Row 0: ['#', 'Mã hàng', 'Tên hàng', 'Ghi chú', 'ĐVT', 'Số lượng', None]
    # Row 1: [None, None, None, None, None, 'Yêu cầu', 'Thực nhận']  (sub-header)
    # Row 2+: data rows
    # Last row: 'Tổng cộng' row

    for row in table[2:]:  # skip header rows
        if not row or not row[0]:
            continue
        # Skip "Tổng cộng" row
        if row[0] and 'Tổng' in str(row[0]):
            continue
        # Skip if first column is not a number
        try:
            int(row[0])
        except (ValueError, TypeError):
            continue

        item_code = str(row[1] or '').strip()
        item_name = str(row[2] or '').strip()
        # Clean up multiline names
        item_name = item_name.replace('\n', ' ').strip()
        note = str(row[3] or '').strip()
        unit = str(row[4] or '').strip()

        try:
            qty = float(row[5] or 0)
        except (ValueError, TypeError):
            qty = 0

        if item_code and qty > 0:
            items.append({
                'item_code': item_code,
                'item_name': item_name,
                'unit': unit,
                'quantity': qty,
                'note': note,
            })

    return items
