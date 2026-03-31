"""
Seed data command — populates the database with sample data for testing.
Usage: python manage.py seed_data
"""
from datetime import date, timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from accounts.models import User
from roasting.models import GreenBeanLot, Machine, RoastBatch, ProductionCost
from roasting.services.fifo_engine import deduct_green_beans, record_green_bean_import
from roasting.services.qr_service import generate_qr_code


class Command(BaseCommand):
    help = 'Seed database with sample data for testing'
    
    def handle(self, *args, **options):
        self.stdout.write('🌱 Seeding database...')
        
        # ─── Users ────────────────────────────────────────
        admin, _ = User.objects.get_or_create(
            username='admin',
            defaults={
                'role': 'admin',
                'first_name': 'Admin',
                'last_name': 'User',
                'is_staff': True,
                'is_superuser': True,
            }
        )
        admin.set_password('admin123')
        admin.save()
        
        manager, _ = User.objects.get_or_create(
            username='manager',
            defaults={
                'role': 'manager',
                'first_name': 'Nguyễn',
                'last_name': 'Quản Lý',
            }
        )
        manager.set_password('manager123')
        manager.save()
        
        roaster1, _ = User.objects.get_or_create(
            username='roaster1',
            defaults={
                'role': 'roaster',
                'first_name': 'Trần',
                'last_name': 'Văn Rang',
            }
        )
        roaster1.set_password('roaster123')
        roaster1.save()
        
        roaster2, _ = User.objects.get_or_create(
            username='roaster2',
            defaults={
                'role': 'roaster',
                'first_name': 'Lê',
                'last_name': 'Thị Rang',
            }
        )
        roaster2.set_password('roaster123')
        roaster2.save()
        
        self.stdout.write(self.style.SUCCESS('  ✓ Users created'))
        
        # ─── Machines ─────────────────────────────────────
        machine_a, _ = Machine.objects.get_or_create(
            name='Probat UG-22',
            defaults={'max_capacity_per_day_kg': Decimal('100')}
        )
        machine_b, _ = Machine.objects.get_or_create(
            name='Giesen W15A',
            defaults={'max_capacity_per_day_kg': Decimal('75')}
        )
        self.stdout.write(self.style.SUCCESS('  ✓ Machines created'))
        
        # ─── Green Bean Lots ──────────────────────────────
        today = date.today()
        lots_data = [
            {
                'lot_code': 'LOT-2026-001',
                'origin': 'Đắk Lắk',
                'supplier': 'HTX Cà Phê Buôn Ma Thuột',
                'import_date': today - timedelta(days=30),
                'quantity_kg': Decimal('500'),
                'price_per_kg': Decimal('95000'),
            },
            {
                'lot_code': 'LOT-2026-002',
                'origin': 'Lâm Đồng',
                'supplier': 'Công Ty Cà Phê Đà Lạt',
                'import_date': today - timedelta(days=20),
                'quantity_kg': Decimal('300'),
                'price_per_kg': Decimal('110000'),
            },
            {
                'lot_code': 'LOT-2026-003',
                'origin': 'Gia Lai',
                'supplier': 'NCC Gia Lai Coffee',
                'import_date': today - timedelta(days=10),
                'quantity_kg': Decimal('400'),
                'price_per_kg': Decimal('88000'),
            },
        ]
        
        lots = []
        for data in lots_data:
            lot, created = GreenBeanLot.objects.get_or_create(
                lot_code=data['lot_code'],
                defaults={**data, 'remaining_quantity_kg': data['quantity_kg']}
            )
            if created:
                record_green_bean_import(lot)
            lots.append(lot)
        
        self.stdout.write(self.style.SUCCESS('  ✓ Green bean lots created'))
        
        # ─── Roast Batches ────────────────────────────────
        batches_data = [
            {
                'roast_date': today - timedelta(days=7),
                'machine': machine_a,
                'roaster': roaster1,
                'green_bean_used_kg': Decimal('50'),
                'roasted_output_kg': Decimal('42'),
                'qc_score': 85,
                'profile_name': 'Medium Roast',
                'temperature_start': 180,
                'temperature_end': 215,
                'roast_duration': 14,
                'qc_note': 'Màu đều, mùi thơm tốt.',
            },
            {
                'roast_date': today - timedelta(days=5),
                'machine': machine_b,
                'roaster': roaster2,
                'green_bean_used_kg': Decimal('30'),
                'roasted_output_kg': Decimal('24.5'),
                'qc_score': 90,
                'profile_name': 'Light Roast',
                'temperature_start': 170,
                'temperature_end': 205,
                'roast_duration': 12,
                'qc_note': 'Acid tốt, hương fruity rõ.',
            },
            {
                'roast_date': today - timedelta(days=3),
                'machine': machine_a,
                'roaster': roaster1,
                'green_bean_used_kg': Decimal('60'),
                'roasted_output_kg': Decimal('49'),
                'qc_score': 78,
                'profile_name': 'Dark Roast',
                'temperature_start': 190,
                'temperature_end': 230,
                'roast_duration': 16,
                'qc_note': 'Hơi cháy nhẹ ở cuối.',
            },
            {
                'roast_date': today - timedelta(days=1),
                'machine': machine_b,
                'roaster': roaster2,
                'green_bean_used_kg': Decimal('40'),
                'roasted_output_kg': Decimal('33.5'),
                'qc_score': 92,
                'profile_name': 'Medium Roast',
                'temperature_start': 180,
                'temperature_end': 218,
                'roast_duration': 15,
                'qc_note': 'Chất lượng tuyệt vời.',
            },
        ]
        
        if RoastBatch.objects.count() == 0:
            for data in batches_data:
                batch = RoastBatch(**data)
                batch.save()
                try:
                    deduct_green_beans(batch, batch.green_bean_used_kg)
                    generate_qr_code(batch)
                except Exception as e:
                    self.stdout.write(self.style.WARNING(f'  ⚠ Batch {batch.batch_code}: {e}'))
            
            self.stdout.write(self.style.SUCCESS('  ✓ Roast batches created'))
        else:
            self.stdout.write('  → Batches already exist, skipping')
        
        # ─── Production Costs ─────────────────────────────
        if ProductionCost.objects.count() == 0:
            batches = RoastBatch.objects.all()
            for batch in batches:
                ProductionCost.objects.create(
                    date=batch.roast_date,
                    packaging_cost=Decimal('150000'),
                    electricity_cost=Decimal('200000'),
                    tool_cost=Decimal('50000'),
                    other_cost=Decimal('30000'),
                    related_batch=batch,
                )
            self.stdout.write(self.style.SUCCESS('  ✓ Production costs created'))
        
        self.stdout.write(self.style.SUCCESS('\n✅ Seed data completed!'))
        self.stdout.write(self.style.SUCCESS('  Login credentials:'))
        self.stdout.write('    admin    / admin123    (Admin)')
        self.stdout.write('    manager  / manager123  (Manager)')
        self.stdout.write('    roaster1 / roaster123  (Roaster)')
        self.stdout.write('    roaster2 / roaster123  (Roaster)')
