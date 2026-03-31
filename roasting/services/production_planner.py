"""
Production Planner
Calculates material requirements from StoreOrder(s) using Recipe BOM,
generates roast batch suggestions with machine capacity awareness,
and clearly shows shortages.
"""
from collections import defaultdict
from decimal import Decimal
from django.db.models import Avg, Sum, Q

from roasting.models import (
    StoreOrder, StoreOrderItem,
    Product, ProductVariant, Recipe, RecipeItem,
    ProductMapping, GreenBeanLot, InventoryItem,
    RoastBatch, Machine,
)


def calculate_production_plan(store_order_ids):
    """
    Calculate production plan from one or more StoreOrders.

    Args:
        store_order_ids: int or list of ints (PK of StoreOrder)

    Matching chain:
        StoreOrderItem.item_code → ProductVariant.scm_item_code
                                 → Product → Recipe → RecipeItem[]
    """
    if isinstance(store_order_ids, (int, str)):
        store_order_ids = [int(store_order_ids)]

    orders = StoreOrder.objects.filter(
        pk__in=store_order_ids).prefetch_related('items')

    items = []
    unmapped_items = []
    no_recipe_items = []
    coffee_needs = defaultdict(Decimal)     # green_bean_name → total kg
    packaging_needs = defaultdict(lambda: {  # material_name → details
        'qty_needed': Decimal('0'), 'unit': '', 'code': ''})
    shortages = []

    for order in orders:
        for po_item in order.items.all():
            result = _resolve_po_item(po_item)

            if result['status'] == 'unmapped':
                unmapped_items.append({
                    'po_item': po_item, 'order': order})
                continue

            if result['status'] == 'no_recipe':
                no_recipe_items.append({
                    'po_item': po_item, 'order': order,
                    'product': result['product'],
                    'variant': result['variant']})
                continue

            product = result['product']
            variant = result['variant']
            recipe = result['recipe']
            qty_ordered = po_item.quantity_requested
            materials = []

            for ri in recipe.items.all():
                qty_needed = ri.quantity * qty_ordered
                qty_available = _get_material_stock(ri)
                sufficient = qty_available >= qty_needed

                materials.append({
                    'name': ri.material_name,
                    'code': ri.material_code,
                    'type': ri.material_type,
                    'qty_needed': qty_needed,
                    'unit': ri.unit,
                    'qty_available': qty_available,
                    'sufficient': sufficient,
                    'shortage': max(Decimal('0'), qty_needed - qty_available),
                })

                if ri.material_type == 'coffee':
                    coffee_needs[ri.material_name] += qty_needed
                else:
                    packaging_needs[ri.material_name]['qty_needed'] += qty_needed
                    packaging_needs[ri.material_name]['unit'] = ri.unit
                    packaging_needs[ri.material_name]['code'] = ri.material_code

                if not sufficient:
                    shortages.append({
                        'material': ri.material_name,
                        'type': ri.material_type,
                        'needed': qty_needed,
                        'available': qty_available,
                        'shortage': qty_needed - qty_available,
                        'unit': ri.unit,
                        'po_code': order.po_code,
                        'product': product.name,
                    })

            items.append({
                'po_item': po_item,
                'order': order,
                'product': product,
                'variant': variant,
                'recipe': recipe,
                'quantity_ordered': qty_ordered,
                'materials': materials,
            })

    # Roast suggestions with machine capacity
    roast_suggestions = _generate_roast_suggestions(coffee_needs)

    # Packaging material summary
    packaging_summary = _build_packaging_summary(packaging_needs)

    # Totals
    total_coffee_needed = sum(coffee_needs.values(), Decimal('0'))
    total_coffee_available = sum(
        (s['available_kg'] for s in roast_suggestions), Decimal('0'))

    return {
        'orders': list(orders),
        'items': items,
        'roast_suggestions': roast_suggestions,
        'packaging_summary': packaging_summary,
        'unmapped_items': unmapped_items,
        'no_recipe_items': no_recipe_items,
        'shortages': shortages,
        'totals': {
            'coffee_kg_needed': total_coffee_needed,
            'coffee_kg_available': total_coffee_available,
            'has_shortages': len(shortages) > 0,
        },
    }


def _resolve_po_item(po_item):
    """Resolve a PO item to Product + Variant + Recipe."""
    # Try matched_variant first
    variant = po_item.matched_variant
    if not variant:
        variant = ProductVariant.objects.filter(
            scm_item_code=po_item.item_code
        ).select_related('product').first()

    if not variant:
        # Try ProductMapping
        mapping = ProductMapping.objects.filter(
            scm_item_code=po_item.item_code
        ).select_related('product').first()
        if mapping and mapping.product:
            variant = ProductVariant.objects.filter(
                product=mapping.product,
                bag_type=mapping.bag_type,
            ).select_related('product').first()

    if not variant:
        return {'status': 'unmapped'}

    product = variant.product
    recipe = Recipe.objects.filter(
        product=product, is_active=True
    ).prefetch_related('items').first()

    if not recipe:
        return {'status': 'no_recipe', 'product': product, 'variant': variant}

    return {
        'status': 'ok',
        'product': product,
        'variant': variant,
        'recipe': recipe,
    }


def _get_material_stock(recipe_item):
    """Get available stock for a recipe item."""
    qty_available = Decimal('0')

    if recipe_item.material_type == 'coffee':
        # Check InventoryItem catalog
        cat_item = InventoryItem.objects.filter(
            Q(name__icontains=recipe_item.material_name) |
            Q(item_code=recipe_item.material_code),
            category_name='Cà Phê Nhân Xanh',
            is_active=True,
        ).first()
        if cat_item:
            qty_available = cat_item.current_stock

        # Also check GreenBeanLot remaining
        lot_stock = GreenBeanLot.objects.filter(
            remaining_quantity_kg__gt=0,
        ).filter(
            Q(origin__icontains=recipe_item.material_name) |
            Q(lot_code__icontains=recipe_item.material_code)
        ).aggregate(total=Sum('remaining_quantity_kg'))['total']
        if lot_stock:
            qty_available = max(qty_available, lot_stock)
    else:
        # Packaging/other material
        cat_item = InventoryItem.objects.filter(
            Q(name__icontains=recipe_item.material_name) |
            Q(item_code=recipe_item.material_code),
            is_active=True,
        ).first()
        if cat_item:
            qty_available = cat_item.current_stock

    return qty_available


def _generate_roast_suggestions(coffee_needs):
    """Generate roast batch suggestions with machine capacity awareness."""
    suggestions = []
    machines = Machine.objects.filter(
        max_capacity_per_day_kg__gt=0
    ).order_by('-max_capacity_per_day_kg')

    max_batch_kg = Decimal('0')
    if machines.exists():
        max_batch_kg = machines.first().max_capacity_per_day_kg

    for green_name, total_needed in coffee_needs.items():
        available_kg = Decimal('0')
        cat_item = InventoryItem.objects.filter(
            Q(name__icontains=green_name),
            category_name='Cà Phê Nhân Xanh',
            is_active=True,
        ).first()
        if cat_item:
            available_kg = cat_item.current_stock

        lot_stock = GreenBeanLot.objects.filter(
            origin__icontains=green_name,
            remaining_quantity_kg__gt=0,
        ).aggregate(total=Sum('remaining_quantity_kg'))['total']
        if lot_stock:
            available_kg = max(available_kg, lot_stock)

        # Average yield from recent batches
        avg_yield = RoastBatch.objects.filter(
            green_coffee_source__icontains=green_name,
        ).aggregate(avg=Avg('yield_percent'))['avg']

        if avg_yield:
            avg_yield = Decimal(str(round(float(avg_yield), 1)))
        else:
            avg_yield = Decimal('80')

        expected_output = total_needed * avg_yield / 100

        # Machine capacity suggestions
        batch_suggestions = []
        if max_batch_kg > 0:
            remaining = total_needed
            batch_num = 1
            for machine in machines:
                while remaining > 0:
                    batch_kg = min(remaining, machine.max_capacity_per_day_kg)
                    batch_suggestions.append({
                        'batch_num': batch_num,
                        'machine': machine.name,
                        'machine_id': machine.id,
                        'green_kg': float(batch_kg),
                        'expected_output': float(batch_kg * avg_yield / 100),
                    })
                    remaining -= batch_kg
                    batch_num += 1
                if remaining <= 0:
                    break

        suggestions.append({
            'green_bean_name': green_name,
            'total_kg_needed': total_needed,
            'available_kg': available_kg,
            'sufficient': available_kg >= total_needed,
            'shortage': max(Decimal('0'), total_needed - available_kg),
            'expected_output_kg': round(expected_output, 2),
            'avg_yield': avg_yield,
            'batch_suggestions': batch_suggestions,
            'num_batches': len(batch_suggestions),
        })

    return suggestions


def _build_packaging_summary(packaging_needs):
    """Build summary of packaging material needs vs availability."""
    summary = []
    for name, info in packaging_needs.items():
        qty_available = Decimal('0')
        cat_item = InventoryItem.objects.filter(
            Q(name__icontains=name) | Q(item_code=info['code']),
            is_active=True,
        ).first()
        if cat_item:
            qty_available = cat_item.current_stock

        summary.append({
            'name': name,
            'qty_needed': info['qty_needed'],
            'qty_available': qty_available,
            'unit': info['unit'],
            'sufficient': qty_available >= info['qty_needed'],
            'shortage': max(Decimal('0'), info['qty_needed'] - qty_available),
        })

    return summary
