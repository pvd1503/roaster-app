"""
Inventory Views — Unified Inventory, Daily Roast
"""
from datetime import date
from decimal import Decimal
import json
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import InventoryOpening, DailyRoastBatch, ImportLog
from .services.stock_engine import (
    get_available_green_stock, create_daily_roast_batch,
    get_daily_summary, get_roasted_stock, InsufficientGreenStockError
)


def _fmt(v, d=1):
    """Format a number for display."""
    return f"{float(v):,.{d}f}"


@login_required
def unified_inventory_view(request):
    """Unified Inventory page — Green + Roasted stock with charts."""
    target_date_str = request.GET.get('date')
    if target_date_str:
        try:
            target_date = date.fromisoformat(target_date_str)
        except ValueError:
            target_date = timezone.now().date()
    else:
        target_date = timezone.now().date()

    s = get_daily_summary(target_date)

    # ── Merge master catalog data (InventoryItem + StockMovement) ──
    from roasting.models import InventoryItem, StockMovement
    from django.db.models import Sum as DSum

    # Green beans from master catalog
    catalog_green = InventoryItem.objects.filter(
        is_active=True,
        category_name='Cà Phê Nhân Xanh',
    )
    catalog_green_items = []
    catalog_green_total = Decimal('0')
    for item in catalog_green:
        stock = item.current_stock
        if stock > 0:
            catalog_green_items.append({
                'id': f'cat_{item.id}',
                'product_name': item.name,
                'item_code': item.item_code,
                'opening_kg': float(stock),
                'used_kg': 0,
                'available_kg': float(stock),
                'f_open': f"{stock:.2f}",
                'f_used': '0.00',
                'f_avail': f"{stock:.2f}",
                'source': 'catalog',
            })
            catalog_green_total += stock

    # Roasted from master catalog
    catalog_roasted = InventoryItem.objects.filter(
        is_active=True,
        category_name='Cà Phê Đã Rang',
    )
    catalog_roasted_items = []
    catalog_roasted_total = Decimal('0')
    for item in catalog_roasted:
        stock = item.current_stock
        if stock > 0:
            catalog_roasted_items.append({
                'product_name': item.name,
                'item_code': item.item_code,
                'opening_kg': float(stock),
                'roasted_kg': 0,
                'total_kg': float(stock),
                'f_open': f"{stock:.2f}",
                'f_roast': '0.00',
                'f_total': f"{stock:.2f}",
                'batches': [],
                'source': 'catalog',
            })
            catalog_roasted_total += stock

    # Blended items from master catalog
    catalog_blended = InventoryItem.objects.filter(
        is_active=True,
        category_name='Cà Phê Đã Blended',
    )
    catalog_blended_items = []
    catalog_blended_total = Decimal('0')
    for item in catalog_blended:
        stock = item.current_stock
        if stock > 0:
            catalog_blended_items.append({
                'product_name': item.name,
                'item_code': item.item_code,
                'total_kg': float(stock),
                'f_total': f"{stock:.2f}",
                'source': 'catalog',
            })
            catalog_blended_total += stock

    # Merge with daily engine data
    all_green = s['green_items'] + catalog_green_items
    all_roasted = s['roasted_items'] + catalog_roasted_items

    total_green = float(Decimal(str(s['current_green_stock_kg'])) + catalog_green_total)
    total_roasted = float(Decimal(str(s['current_roasted_stock_kg'])) + catalog_roasted_total)

    # ── Arabica / Robusta breakdown ──
    green_arabica = sum(
        float(i.get('available_kg', 0) or i.get('opening_kg', 0))
        for i in all_green if 'Green_A' in i.get('product_name', '')
    )
    green_robusta = sum(
        float(i.get('available_kg', 0) or i.get('opening_kg', 0))
        for i in all_green if 'Green_R' in i.get('product_name', '')
    )
    roasted_arabica = sum(
        float(i.get('total_kg', 0) or i.get('opening_kg', 0))
        for i in all_roasted if 'Roasted_A' in i.get('product_name', '')
    )
    roasted_robusta = sum(
        float(i.get('total_kg', 0) or i.get('opening_kg', 0))
        for i in all_roasted if 'Roasted_R' in i.get('product_name', '')
    )

    # Pre-format all numeric values for template display
    ctx = {
        'target_date': target_date,
        'has_data': s['has_data'] or catalog_green_items or catalog_roasted_items,
        # KPI values (formatted strings)
        'current_green': _fmt(total_green),
        'current_roasted': _fmt(total_roasted),
        'total_stock': _fmt(total_green + total_roasted),
        'opening_green': _fmt(s['total_opening_green_kg']),
        'opening_roasted': _fmt(s['total_opening_roasted_kg']),
        'green_used': _fmt(s['total_green_used_kg']),
        'roasted_produced': _fmt(s['total_roasted_produced_kg']),
        'batch_count': s['batch_count'],
        'green_count': len(all_green),
        'roasted_count': len(all_roasted),
        # Data lists (merged)
        'green_items': all_green,
        'roasted_items': all_roasted,
        'blended_items': catalog_blended_items,
        'roaster_yields': s['roaster_yields'],
        # Catalog totals
        'catalog_green_total': _fmt(float(catalog_green_total)),
        'catalog_roasted_total': _fmt(float(catalog_roasted_total)),
        'catalog_blended_total': _fmt(float(catalog_blended_total)),
        # Arabica / Robusta breakdown
        'green_arabica': _fmt(green_arabica),
        'green_robusta': _fmt(green_robusta),
        'roasted_arabica': _fmt(roasted_arabica),
        'roasted_robusta': _fmt(roasted_robusta),
        # JSON for charts
        'chart_json': json.dumps(s['chart_data']),
    }

    # ── Monthly Yield for the Yield tab ──
    from django.db.models import Sum, Count, Avg
    month_start = target_date.replace(day=1)
    if target_date.month == 12:
        month_end = target_date.replace(year=target_date.year + 1, month=1, day=1)
    else:
        month_end = target_date.replace(month=target_date.month + 1, day=1)

    monthly_batches_qs = DailyRoastBatch.objects.filter(
        roast_date__gte=month_start,
        roast_date__lt=month_end,
    )

    # Yield per roaster (monthly)
    yield_by_roaster = monthly_batches_qs.values(
        'roaster__username',
        'roaster__first_name',
        'roaster__last_name',
    ).annotate(
        total_input=Sum('input_weight_kg'),
        total_output=Sum('output_weight_kg'),
        batch_count=Count('id'),
        avg_yield=Avg('yield_percent'),
    ).order_by('-total_output')

    monthly_yields = []
    for r in yield_by_roaster:
        name = f"{r['roaster__first_name'] or ''} {r['roaster__last_name'] or ''}".strip() or r['roaster__username']
        monthly_yields.append({
            'roaster_name': name,
            'total_input_kg': round(float(r['total_input'] or 0), 1),
            'total_output_kg': round(float(r['total_output'] or 0), 1),
            'batch_count': r['batch_count'],
            'avg_yield_percent': round(float(r['avg_yield'] or 0), 1),
        })

    # Individual batch list (monthly)
    monthly_batch_list = list(
        monthly_batches_qs.select_related('roaster')
        .order_by('-roast_date', '-id')
        .values(
            'id', 'roast_date', 'green_coffee_name',
            'input_weight_kg', 'output_weight_kg', 'yield_percent',
            'roaster__first_name', 'roaster__last_name', 'roaster__username',
        )[:50]
    )
    for b in monthly_batch_list:
        name = f"{b['roaster__first_name'] or ''} {b['roaster__last_name'] or ''}".strip() or b['roaster__username']
        b['roaster_name'] = name
        b['input_kg'] = round(float(b['input_weight_kg'] or 0), 1)
        b['output_kg'] = round(float(b['output_weight_kg'] or 0), 1)
        b['yield_pct'] = round(float(b['yield_percent'] or 0), 1)

    ctx['monthly_yields'] = monthly_yields
    ctx['monthly_batches'] = monthly_batch_list
    ctx['filter_month_label'] = target_date.strftime('%m/%Y')
    ctx['monthly_total_input'] = round(sum(r['total_input_kg'] for r in monthly_yields), 1)
    ctx['monthly_total_output'] = round(sum(r['total_output_kg'] for r in monthly_yields), 1)
    ctx['monthly_batch_count'] = sum(r['batch_count'] for r in monthly_yields)

    return render(request, 'inventory/inventory_unified.html', ctx)


@login_required
def daily_roast_form_view(request):
    """Create a daily roast batch."""
    today = timezone.now().date()
    green_stock = get_available_green_stock(today)

    if request.method == 'POST':
        try:
            inventory_item_id = int(request.POST.get('inventory_item'))
            input_weight = Decimal(request.POST.get('input_weight_kg', '0'))
            output_weight = Decimal(request.POST.get('output_weight_kg', '0'))

            if input_weight <= 0 or output_weight <= 0:
                raise ValueError("Khối lượng phải lớn hơn 0.")

            batch = create_daily_roast_batch(
                roast_date=today,
                roaster=request.user,
                inventory_item_id=inventory_item_id,
                input_weight_kg=input_weight,
                output_weight_kg=output_weight,
            )

            messages.success(
                request,
                f"✅ {batch.green_coffee_name} → {batch.roasted_product_name} | "
                f"{batch.input_weight_kg}→{batch.output_weight_kg}kg | "
                f"Yield: {batch.yield_percent:.1f}%"
            )
            return redirect('daily_roast_list')

        except InsufficientGreenStockError as e:
            messages.error(request, str(e))
        except ValueError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f'Lỗi: {str(e)}')

    return render(request, 'inventory/daily_roast_form.html', {
        'green_stock': green_stock,
        'today': today,
    })


@login_required
def daily_roast_list_view(request):
    """View today's roast batches."""
    today = timezone.now().date()
    batches = DailyRoastBatch.objects.filter(
        roast_date=today
    ).select_related('roaster', 'inventory_item')

    if request.user.role == 'roaster':
        batches = batches.filter(roaster=request.user)

    return render(request, 'inventory/daily_roast_list.html', {
        'batches': batches,
        'today': today,
    })


# ═══════════════════════════════════════════════════════════════
# API
# ═══════════════════════════════════════════════════════════════

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def daily_summary_api(request):
    """GET /inventory/api/daily-summary/?date=YYYY-MM-DD"""
    target_date_str = request.query_params.get('date')
    if target_date_str:
        target_date = date.fromisoformat(target_date_str)
    else:
        target_date = timezone.now().date()
    return Response(get_daily_summary(target_date))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def green_stock_api(request):
    """GET /inventory/api/green-stock/?date=YYYY-MM-DD"""
    target_date_str = request.query_params.get('date')
    if target_date_str:
        target_date = date.fromisoformat(target_date_str)
    else:
        target_date = timezone.now().date()
    return Response(get_available_green_stock(target_date))
