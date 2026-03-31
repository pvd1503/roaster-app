"""
Excel Parser Service
Parses inventory Excel files from XRDDMMYY folders.
Extracts Green_ and Roasted_ items with quantities from column G.
"""
import os
import re
import logging
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from openpyxl import load_workbook
from django.db import transaction

from inventory.models import InventoryOpening, ImportLog

logger = logging.getLogger(__name__)


class ExcelParseError(Exception):
    """Raised when Excel file cannot be parsed correctly."""
    pass


class DuplicateImportError(Exception):
    """Raised when trying to import for a date that already has data."""
    pass


def parse_folder_name(folder_name):
    """
    Parse XRDDMMYY folder name to extract date.
    
    Args:
        folder_name: str like 'XR150326'
    
    Returns:
        date object
    
    Raises:
        ValueError if format is invalid
    """
    folder_name = folder_name.strip()
    pattern = r'^XR(\d{2})(\d{2})(\d{2})$'
    match = re.match(pattern, folder_name.upper())
    
    if not match:
        raise ValueError(
            f"Tên thư mục '{folder_name}' không đúng format. "
            f"Phải là XRDDMMYY (ví dụ: XR150326 = 15/03/2026)"
        )
    
    day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    year_full = 2000 + year  # Assume 20xx
    
    try:
        return date(year_full, month, day)
    except ValueError:
        raise ValueError(
            f"Ngày không hợp lệ: {day:02d}/{month:02d}/{year_full}"
        )


def find_excel_file(folder_path):
    """
    Find the first Excel file in the given folder.
    
    Returns:
        str: full path to the Excel file
    
    Raises:
        FileNotFoundError if no Excel file found
    """
    if not os.path.exists(folder_path):
        raise FileNotFoundError(f"Thư mục không tồn tại: {folder_path}")
    
    excel_extensions = ('.xlsx', '.xls', '.xlsm')
    for filename in os.listdir(folder_path):
        if filename.lower().endswith(excel_extensions) and not filename.startswith('~'):
            return os.path.join(folder_path, filename)
    
    raise FileNotFoundError(
        f"Không tìm thấy file Excel trong thư mục: {folder_path}"
    )


def parse_excel_file(file_path):
    """
    Parse an Excel file and extract Green_ and Roasted_ items.
    
    Reads column A (product name) and column G (quantity in kg).
    
    Args:
        file_path: str - path to the Excel file
    
    Returns:
        list of dicts: [{product_name, product_type, quantity_kg}, ...]
    """
    try:
        wb = load_workbook(file_path, read_only=True, data_only=True)
    except Exception as e:
        raise ExcelParseError(f"Không thể đọc file Excel: {e}")
    
    ws = wb.active
    if ws is None:
        raise ExcelParseError("File Excel không có sheet nào.")
    
    items = []
    errors = []
    
    for row_num, row in enumerate(ws.iter_rows(min_row=1, values_only=True), start=1):
        # Column A = index 0, Column G = index 6
        if len(row) < 7:
            continue
        
        cell_a = row[0]  # Product name
        cell_g = row[6]  # Quantity in kg
        
        if cell_a is None or cell_g is None:
            continue
        
        product_name = str(cell_a).strip()
        
        # Classify product type
        product_type = None
        if product_name.startswith('Green_'):
            product_type = 'GREEN'
        elif product_name.startswith('Roasted_'):
            product_type = 'ROASTED'
        else:
            continue  # Skip rows that don't match
        
        # Parse quantity
        try:
            quantity = Decimal(str(cell_g)).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError, TypeError):
            errors.append(f"Dòng {row_num}: Không đọc được số lượng '{cell_g}' cho '{product_name}'")
            continue
        
        # Skip zero or negative quantities
        if quantity <= 0:
            logger.warning(f"Row {row_num}: Skipping '{product_name}' with quantity {quantity}")
            continue
        
        items.append({
            'product_name': product_name,
            'product_type': product_type,
            'quantity_kg': quantity,
        })
    
    wb.close()
    
    if errors:
        logger.warning(f"Parse warnings for {file_path}: {errors}")
    
    return items, errors


@transaction.atomic
def import_inventory_from_excel(file_path, folder_name, inventory_date):
    """
    Full import pipeline: parse Excel, validate, create InventoryOpening records.
    
    Args:
        file_path: str - path to the Excel file (or InMemoryUploadedFile)
        folder_name: str - XRDDMMYY folder name
        inventory_date: date - the date parsed from folder name
    
    Returns:
        dict with import summary
    
    Raises:
        DuplicateImportError: if date already imported
        ExcelParseError: if file format is wrong
    """
    # Check for duplicate import
    if ImportLog.objects.filter(date=inventory_date, status='SUCCESS').exists():
        raise DuplicateImportError(
            f"Dữ liệu ngày {inventory_date.strftime('%d/%m/%Y')} đã được import trước đó. "
            f"Không thể import trùng lặp."
        )
    
    # Parse the Excel file
    file_name = os.path.basename(file_path) if isinstance(file_path, str) else file_path.name
    items, parse_errors = parse_excel_file(file_path)
    
    if not items:
        # Log the error
        ImportLog.objects.create(
            date=inventory_date,
            folder_name=folder_name,
            file_name=file_name,
            status='ERROR',
            error_message='Không tìm thấy dữ liệu Green_ hoặc Roasted_ trong file.'
        )
        raise ExcelParseError("Không tìm thấy dữ liệu hợp lệ trong file Excel.")
    
    # Create InventoryOpening records
    green_count = 0
    roasted_count = 0
    total_green_kg = Decimal('0')
    total_roasted_kg = Decimal('0')
    
    for item in items:
        InventoryOpening.objects.create(
            date=inventory_date,
            product_name=item['product_name'],
            product_type=item['product_type'],
            quantity_kg=item['quantity_kg'],
            source_file=file_name,
        )
        
        if item['product_type'] == 'GREEN':
            green_count += 1
            total_green_kg += item['quantity_kg']
        else:
            roasted_count += 1
            total_roasted_kg += item['quantity_kg']
    
    # Log successful import
    import_log = ImportLog.objects.create(
        date=inventory_date,
        folder_name=folder_name,
        file_name=file_name,
        status='SUCCESS',
        green_count=green_count,
        roasted_count=roasted_count,
        total_green_kg=total_green_kg,
        total_roasted_kg=total_roasted_kg,
    )
    
    return {
        'date': inventory_date.strftime('%d/%m/%Y'),
        'file_name': file_name,
        'green_count': green_count,
        'roasted_count': roasted_count,
        'total_green_kg': float(total_green_kg),
        'total_roasted_kg': float(total_roasted_kg),
        'total_items': len(items),
        'parse_warnings': parse_errors,
    }


@transaction.atomic
def import_inventory_from_upload(uploaded_file, folder_name):
    """
    Import from a Django UploadedFile (used from form upload).
    Saves file temporarily, parses it, then creates records.
    """
    import tempfile
    import shutil
    
    inventory_date = parse_folder_name(folder_name)
    
    # Save uploaded file to temp location
    suffix = os.path.splitext(uploaded_file.name)[1]
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        for chunk in uploaded_file.chunks():
            tmp.write(chunk)
        tmp_path = tmp.name
    
    try:
        result = import_inventory_from_excel(tmp_path, folder_name, inventory_date)
        return result
    finally:
        os.unlink(tmp_path)
