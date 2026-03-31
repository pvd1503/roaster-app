"""
Import inventory catalog from BAO_CAO_TON_KHO_HIEN_TAI.xlsx into InventoryItem model.
Also creates OPENING StockMovement entries for initial stock.

Usage:
    python manage.py import_inventory_catalog
"""
from decimal import Decimal
from datetime import date
from django.core.management.base import BaseCommand
from roasting.models import InventoryItem, StockMovement


class Command(BaseCommand):
    help = 'Import inventory catalog from Excel file'

    def handle(self, *args, **options):
        try:
            import openpyxl
        except ImportError:
            self.stdout.write(self.style.ERROR('openpyxl required: pip install openpyxl'))
            return

        filepath = 'Input inventory/BAO_CAO_TON_KHO_HIEN_TAI.xlsx'
        wb = openpyxl.load_workbook(filepath, read_only=True)
        ws = wb['Dữ liệu']

        created = 0
        updated = 0
        movements = 0
        today = date.today()

        for row in ws.iter_rows(min_row=4, values_only=True):
            if not row[0]:
                continue

            item_code = str(row[0]).strip()
            name = str(row[1] or '').strip()
            unit_code = str(row[2] or '').strip()
            unit_name = str(row[3] or '').strip()
            cat_code = str(row[4] or '').strip()
            cat_name = str(row[5] or '').strip()
            qty = Decimal(str(row[6])) if row[6] else Decimal('0')

            item, is_new = InventoryItem.objects.update_or_create(
                item_code=item_code,
                defaults={
                    'name': name,
                    'unit_code': unit_code,
                    'unit_name': unit_name,
                    'category_code': cat_code,
                    'category_name': cat_name,
                    'current_stock': qty,
                }
            )

            if is_new:
                created += 1
            else:
                updated += 1

            # Create OPENING stock movement if stock > 0
            if qty > 0:
                StockMovement.objects.get_or_create(
                    item=item,
                    movement_date=today,
                    movement_type='OPENING',
                    defaults={
                        'quantity': qty,
                        'reference_code': 'INITIAL_IMPORT',
                        'note': f'Tồn kho từ {filepath}',
                    }
                )
                movements += 1

        wb.close()

        self.stdout.write(self.style.SUCCESS(
            f'\n✅ Import complete:'
            f'\n   📦 {created} items created'
            f'\n   🔄 {updated} items updated'
            f'\n   📋 {movements} opening movements'
        ))
