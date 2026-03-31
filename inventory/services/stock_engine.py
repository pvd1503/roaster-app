"""
Stock Engine — v2
Manages real-time stock calculations with Green→Roasted auto-conversion.
Roasted stock tracked by batch date for FIFO.
"""
import json
from datetime import timedelta
from decimal import Decimal
from django.db.models import Sum, Avg, Count, F, Q
from django.db import transaction

from inventory.models import InventoryOpening, DailyRoastBatch


class InsufficientGreenStockError(Exception):
    """Raised when roasters try to use more green coffee than available."""
    pass


def get_available_green_stock(target_date):
    """
    Get available green coffee items for a date.
    Available = opening quantity - sum of input_weight from DailyRoastBatch for that item.
    """
    opening_items = InventoryOpening.objects.filter(
        date=target_date,
        product_type='GREEN'
    )
    
    result = []
    for item in opening_items:
        used = DailyRoastBatch.objects.filter(
            inventory_item=item,
            roast_date=target_date
        ).aggregate(total=Sum('input_weight_kg'))['total'] or Decimal('0')
        
        available = item.quantity_kg - used
        
        result.append({
            'id': item.id,
            'product_name': item.product_name,
            'opening_kg': float(item.quantity_kg),
            'used_kg': float(used),
            'available_kg': float(available),
            'f_open': f"{item.quantity_kg:.2f}",
            'f_used': f"{used:.2f}",
            'f_avail': f"{available:.2f}",
        })
    
    return result


def get_roasted_stock(target_date):
    """
    Get roasted stock for a date:
      1. Opening roasted inventory from Excel import
      2. + Output from roast batches (auto-converted Green→Roasted)
    
    Groups by roasted product name with FIFO detail by batch date.
    """
    # Opening roasted items from Excel
    opening_roasted = list(
        InventoryOpening.objects.filter(
            date=target_date,
            product_type='ROASTED'
        ).values('product_name', 'quantity_kg')
    )
    
    # Roasted output from today's batches (grouped by product name + date for FIFO)
    roast_output = (
        DailyRoastBatch.objects.filter(roast_date=target_date)
        .values('roasted_product_name', 'roast_date')
        .annotate(total_output=Sum('output_weight_kg'))
        .order_by('roasted_product_name')
    )
    
    product_map = {}
    
    for item in opening_roasted:
        name = item['product_name']
        if name not in product_map:
            product_map[name] = {
                'product_name': name,
                'opening_kg': 0, 'roasted_kg': 0,
                'total_kg': 0, 'batches': [],
            }
        product_map[name]['opening_kg'] += float(item['quantity_kg'])
        product_map[name]['total_kg'] += float(item['quantity_kg'])
    
    for batch in roast_output:
        name = batch['roasted_product_name']
        if name not in product_map:
            product_map[name] = {
                'product_name': name,
                'opening_kg': 0, 'roasted_kg': 0,
                'total_kg': 0, 'batches': [],
            }
        qty = float(batch['total_output'] or 0)
        product_map[name]['roasted_kg'] += qty
        product_map[name]['total_kg'] += qty
        product_map[name]['batches'].append({
            'date': str(batch['roast_date']),
            'output_kg': f"{qty:.1f}",
        })
    
    # Add formatted strings
    result = sorted(product_map.values(), key=lambda x: x['product_name'])
    for r in result:
        r['f_open'] = f"{r['opening_kg']:.2f}"
        r['f_roast'] = f"{r['roasted_kg']:.2f}"
        r['f_total'] = f"{r['total_kg']:.2f}"
    return result


def get_roasted_stock_fifo(target_date):
    """
    Get detailed FIFO breakdown for roasted stock.
    Returns batches ordered by oldest roast_date first.
    """
    batches = (
        DailyRoastBatch.objects.filter(roast_date__lte=target_date)
        .values('roasted_product_name', 'roast_date')
        .annotate(
            total_output=Sum('output_weight_kg'),
            batch_count=Count('id'),
        )
        .order_by('roast_date', 'roasted_product_name')
    )
    return list(batches)


def validate_green_stock(inventory_item_id, input_weight_kg, target_date):
    """Check if there's enough green stock for a roast batch."""
    try:
        item = InventoryOpening.objects.get(id=inventory_item_id)
    except InventoryOpening.DoesNotExist:
        raise InsufficientGreenStockError("Mục tồn kho không tồn tại.")
    
    if item.product_type != 'GREEN':
        raise InsufficientGreenStockError("Chỉ có thể rang nhân xanh (Green).")
    
    used = DailyRoastBatch.objects.filter(
        inventory_item=item,
        roast_date=target_date
    ).aggregate(total=Sum('input_weight_kg'))['total'] or Decimal('0')
    
    available = item.quantity_kg - used
    input_weight = Decimal(str(input_weight_kg))
    
    if input_weight > available:
        raise InsufficientGreenStockError(
            f"Không đủ tồn kho! '{item.product_name}' chỉ còn {available:.2f}kg, "
            f"bạn yêu cầu {input_weight:.2f}kg."
        )
    
    return True


@transaction.atomic
def create_daily_roast_batch(roast_date, roaster, inventory_item_id, input_weight_kg, output_weight_kg):
    """
    Create a new daily roast batch with stock validation.
    Auto-converts Green→Roasted product name.
    """
    input_weight = Decimal(str(input_weight_kg))
    output_weight = Decimal(str(output_weight_kg))
    
    if input_weight <= 0 or output_weight <= 0:
        raise ValueError("Khối lượng phải lớn hơn 0.")
    
    if output_weight > input_weight:
        raise ValueError("Khối lượng đầu ra không thể lớn hơn đầu vào.")
    
    item = InventoryOpening.objects.get(id=inventory_item_id)
    validate_green_stock(inventory_item_id, input_weight, roast_date)
    
    # Auto-generate roasted name
    roasted_name = DailyRoastBatch.convert_green_to_roasted(item.product_name)
    
    batch = DailyRoastBatch.objects.create(
        roast_date=roast_date,
        roaster=roaster,
        green_coffee_name=item.product_name,
        roasted_product_name=roasted_name,
        inventory_item=item,
        input_weight_kg=input_weight,
        output_weight_kg=output_weight,
    )
    
    return batch


def get_inventory_chart_data(target_date, days=14):
    """
    Get historical inventory data for chart display.
    Returns daily green/roasted totals for the last N days.
    """
    labels = []
    green_series = []
    roasted_series = []
    
    for i in range(days - 1, -1, -1):
        d = target_date - timedelta(days=i)
        labels.append(d.strftime('%d/%m'))
        
        # Opening green
        opening_green = InventoryOpening.objects.filter(
            date=d, product_type='GREEN'
        ).aggregate(total=Sum('quantity_kg'))['total'] or Decimal('0')
        
        # Green used that day
        green_used = DailyRoastBatch.objects.filter(
            roast_date=d
        ).aggregate(total=Sum('input_weight_kg'))['total'] or Decimal('0')
        
        current_green = float(opening_green - green_used)
        green_series.append(max(current_green, 0))
        
        # Opening roasted + produced that day
        opening_roasted = InventoryOpening.objects.filter(
            date=d, product_type='ROASTED'
        ).aggregate(total=Sum('quantity_kg'))['total'] or Decimal('0')
        
        roasted_produced = DailyRoastBatch.objects.filter(
            roast_date=d
        ).aggregate(total=Sum('output_weight_kg'))['total'] or Decimal('0')
        
        roasted_series.append(float(opening_roasted + roasted_produced))
    
    return {
        'labels': labels,
        'green_series': green_series,
        'roasted_series': roasted_series,
    }


def get_daily_summary(target_date):
    """
    Full summary for unified inventory page:
    KPIs, green stock, roasted stock (with FIFO), chart data, yield by roaster.
    """
    opening_qs = InventoryOpening.objects.filter(date=target_date)
    
    total_opening_green = opening_qs.filter(
        product_type='GREEN'
    ).aggregate(total=Sum('quantity_kg'))['total'] or Decimal('0')
    
    total_opening_roasted = opening_qs.filter(
        product_type='ROASTED'
    ).aggregate(total=Sum('quantity_kg'))['total'] or Decimal('0')
    
    batches = DailyRoastBatch.objects.filter(roast_date=target_date)
    
    total_green_used = batches.aggregate(
        total=Sum('input_weight_kg')
    )['total'] or Decimal('0')
    
    total_roasted_produced = batches.aggregate(
        total=Sum('output_weight_kg')
    )['total'] or Decimal('0')
    
    current_green_stock = total_opening_green - total_green_used
    current_roasted_stock = total_opening_roasted + total_roasted_produced
    
    # Yield per roaster
    yield_by_roaster = batches.values(
        'roaster__username',
        'roaster__first_name',
        'roaster__last_name'
    ).annotate(
        total_input=Sum('input_weight_kg'),
        total_output=Sum('output_weight_kg'),
        batch_count=Count('id'),
        avg_yield=Avg('yield_percent'),
    ).order_by('-total_output')
    
    roaster_yields = []
    for r in yield_by_roaster:
        name = f"{r['roaster__first_name'] or ''} {r['roaster__last_name'] or ''}".strip() or r['roaster__username']
        roaster_yields.append({
            'roaster_name': name,
            'total_input_kg': float(r['total_input'] or 0),
            'total_output_kg': float(r['total_output'] or 0),
            'batch_count': r['batch_count'],
            'avg_yield_percent': round(float(r['avg_yield'] or 0), 1),
        })
    
    # Green items detail
    green_items = get_available_green_stock(target_date)
    
    # Roasted items (opening + batch output, grouped)
    roasted_items = get_roasted_stock(target_date)
    
    # Chart data (14 days)
    chart_data = get_inventory_chart_data(target_date, days=14)
    
    return {
        'date': str(target_date),
        'has_data': opening_qs.exists() or batches.exists(),
        'total_opening_green_kg': float(total_opening_green),
        'total_opening_roasted_kg': float(total_opening_roasted),
        'total_green_used_kg': float(total_green_used),
        'total_roasted_produced_kg': float(total_roasted_produced),
        'current_green_stock_kg': float(current_green_stock),
        'current_roasted_stock_kg': float(current_roasted_stock),
        'total_stock_kg': float(current_green_stock + current_roasted_stock),
        'batch_count': batches.count(),
        'green_count': len(green_items),
        'roasted_count': len(roasted_items),
        'roaster_yields': roaster_yields,
        'green_items': green_items,
        'roasted_items': roasted_items,
        'chart_data': chart_data,
    }
