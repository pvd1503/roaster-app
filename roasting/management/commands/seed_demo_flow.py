"""
Seed demo data for the full order → ship flow.
Creates: ProductMappings, Recipes, RoastedCoffeeLots, PackagedProductStock.
Usage: python manage.py seed_demo_flow
"""
from datetime import date, timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction
from roasting.models import (
    Product, ProductVariant, ProductMapping,
    Recipe, RecipeItem,
    RoastedCoffeeLot, PackagedProductStock,
    RoastBatch, GreenBeanLot,
)


class Command(BaseCommand):
    help = 'Seed demo data for the full order-to-ship flow'

    def handle(self, *args, **options):
        self.stdout.write('🚀 Seeding demo flow data...\n')

        with transaction.atomic():
            self._create_product_mappings()
            self._create_recipes()
            self._create_roasted_lots_and_stock()

        self.stdout.write(self.style.SUCCESS('\n✅ Demo flow data seeded!'))
        self.stdout.write('  Now you can test: Store Order → Confirm → Ship → Invoice')

    def _create_product_mappings(self):
        """Create ProductMapping for every ProductVariant that has an SCM code."""
        created = 0
        for variant in ProductVariant.objects.filter(
            scm_item_code__isnull=False
        ).exclude(scm_item_code='').select_related('product'):
            _, was_created = ProductMapping.objects.get_or_create(
                scm_item_code=variant.scm_item_code,
                defaults={
                    'scm_item_name': variant.scm_item_name or variant.product.name,
                    'product': variant.product,
                    'bag_type': variant.bag_type,
                }
            )
            if was_created:
                created += 1

        self.stdout.write(self.style.SUCCESS(
            f'  ✓ ProductMapping: {created} created '
            f'(total: {ProductMapping.objects.count()})'
        ))

    def _create_recipes(self):
        """Create basic recipes for products that don't have one."""
        # Coffee weight needed per bag type (approximate green bean equivalent)
        bag_coffee_kg = {
            '5kg': Decimal('6.0'),    # ~20% loss
            '1kg': Decimal('1.2'),
            '200g': Decimal('0.25'),
            '125g': Decimal('0.16'),
            'dripbag': Decimal('0.15'),
        }

        created = 0
        for product in Product.objects.all():
            if Recipe.objects.filter(product=product, is_active=True).exists():
                continue

            recipe = Recipe.objects.create(
                product=product,
                effective_date=date.today() - timedelta(days=30),
                is_active=True,
            )

            # Determine primary bag type from variants
            variants = product.variants.all()
            bag_type = variants.first().bag_type if variants.exists() else '200g'
            coffee_qty = bag_coffee_kg.get(bag_type, Decimal('0.25'))

            # Coffee material
            if product.product_type == 'blend':
                RecipeItem.objects.create(
                    recipe=recipe,
                    material_type='coffee',
                    material_code=f'BLEND-{product.code}',
                    material_name=f'Blend Coffee ({product.name})',
                    quantity=coffee_qty,
                    unit='Kg',
                )
            else:
                RecipeItem.objects.create(
                    recipe=recipe,
                    material_type='coffee',
                    material_code=f'GREEN-{product.code}',
                    material_name=f'Green Bean ({product.name})',
                    quantity=coffee_qty,
                    unit='Kg',
                )

            # Packaging material
            RecipeItem.objects.create(
                recipe=recipe,
                material_type='packaging',
                material_code=f'PKG-{bag_type}',
                material_name=f'Túi đựng {bag_type}',
                quantity=Decimal('1'),
                unit='Cái',
            )

            created += 1

        self.stdout.write(self.style.SUCCESS(
            f'  ✓ Recipes: {created} created '
            f'(total active: {Recipe.objects.filter(is_active=True).count()})'
        ))

    def _create_roasted_lots_and_stock(self):
        """Create RoastedCoffeeLots and PackagedProductStock for demo."""
        today = date.today()

        # Products to create stock for (top sellers for demo)
        demo_products = [
            # (product_code, bag_type, quantity, days_ago_packed)
            ('SP-001', '1kg', 20, 5),     # Blend Milk Base 1kg
            ('SP-007', '1kg', 15, 4),     # Blend Fine Robusta 1kg
            ('SP-008', '1kg', 10, 3),     # Blend Ethiopia 1kg
            ('SP-002', '200g', 30, 5),    # Kenya 200g
            ('SP-005', '200g', 25, 4),    # Liberica M'Drak 200g
            ('SP-005', '125g', 20, 4),    # Liberica M'Drak 125g
            ('SP-006', '200g', 15, 3),    # Single Farm Sidama 200g
            ('SP-009', '200g', 20, 3),    # Costa Rica 200g
            ('SP-010', '200g', 25, 2),    # Fine Robusta Cư M'Gar 200g
            ('SP-010', '125g', 20, 2),    # Fine Robusta Cư M'Gar 125g
            ('SP-011', '200g', 15, 2),    # The Little Prince's Love 200g
            ('SP-012', '200g', 30, 1),    # Fine Robusta 200g
            ('SP-013', '200g', 20, 1),    # Made Me An African 200g
            ('SP-014', '200g', 15, 3),    # Catimor Điện Biên 200g
            ('SP-015', '200g', 20, 2),    # Brazil Vinhal 200g
            ('SP-020', '200g', 15, 1),    # Fine Robusta Honey 200g
            ('SP-024', '200g', 10, 1),    # Arabica NY5730 200g
            ('SP-025', '200g', 12, 1),    # Hộp Single Farm Sidama 200g
        ]

        lots_created = 0
        stock_created = 0

        for product_code, bag_type, qty, days_ago in demo_products:
            try:
                product = Product.objects.get(code=product_code)
            except Product.DoesNotExist:
                continue

            # Check if stock already exists for this product + bag_type with enough qty
            existing = PackagedProductStock.objects.filter(
                product=product,
                bag_type=bag_type,
                quantity_available__gte=qty,
            ).first()
            if existing:
                continue

            # Create or reuse a RoastedCoffeeLot
            lot_code = f'DEMO-{product_code}-{today.strftime("%Y%m%d")}'
            lot, lot_created = RoastedCoffeeLot.objects.get_or_create(
                code=lot_code,
                defaults={
                    'product': product,
                    'blend_type': 'blend' if product.product_type == 'blend' else 'single',
                    'total_kg': Decimal(str(qty * 0.25)),
                    'remaining_kg': Decimal(str(qty * 0.25)),
                }
            )
            if lot_created:
                lots_created += 1

            # Create PackagedProductStock
            packed_date = today - timedelta(days=days_ago)
            _, was_created = PackagedProductStock.objects.get_or_create(
                roasted_lot=lot,
                product=product,
                bag_type=bag_type,
                defaults={
                    'quantity_total': qty,
                    'quantity_available': qty,
                    'packed_date': packed_date,
                }
            )
            if was_created:
                stock_created += 1

        self.stdout.write(self.style.SUCCESS(
            f'  ✓ RoastedCoffeeLots: {lots_created} created'
        ))
        self.stdout.write(self.style.SUCCESS(
            f'  ✓ PackagedProductStock: {stock_created} created '
            f'(total: {PackagedProductStock.objects.count()})'
        ))
