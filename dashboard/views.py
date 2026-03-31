from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db.models import Sum, Avg, Count
from django.db.models.functions import TruncDay
from datetime import date, timedelta
from decimal import Decimal
from calendar import monthrange
import json


@login_required
def dashboard_view(request):
    """Main dashboard page — server-side rendered with month filter."""
    from roasting.models import (
        GreenBeanLot, RoastBatch, Machine,
        FinishedProduct, PackagingRecord, FinishedProductSource,
        SalesOrder, SalesOrderItem,
    )
    from roasting.services.performance_engine import get_roaster_performance
    from roasting.services.machine_engine import get_machine_utilization
    from roasting.services.cost_engine import get_monthly_cost_summary

    today = timezone.localdate()

    # ── Month filter ──
    filter_month = request.GET.get('month', '')
    if filter_month:
        try:
            y, m = map(int, filter_month.split('-'))
            month_start = date(y, m, 1)
            _, last = monthrange(y, m)
            month_end = date(y, m, last)
        except Exception:
            month_start = today.replace(day=1)
            _, last = monthrange(today.year, today.month)
            month_end = date(today.year, today.month, last)
    else:
        month_start = today.replace(day=1)
        _, last = monthrange(today.year, today.month)
        month_end = date(today.year, today.month, last)
        filter_month = today.strftime('%Y-%m')

    month_choices = []
    for offset in range(12):
        mm = today.month - offset
        yy = today.year
        while mm <= 0:
            mm += 12
            yy -= 1
        val = f'{yy}-{mm:02d}'
        label = f'Tháng {mm}/{yy}'
        month_choices.append({'value': val, 'label': label})

    # ── 1. Inventory Info Box (3-Tier) ──
    from roasting.models import (
        InventoryItem as CatalogItem,
        RoastedCoffeeLot, PackagedProductStock)

    # Tier 1: Green beans from catalog
    total_green_bean = float(
        CatalogItem.objects.filter(
            is_active=True, category_name='Cà Phê Nhân Xanh'
        ).aggregate(s=Sum('current_stock'))['s'] or 0)

    # Tier 2: Roasted lots (remaining kg)
    total_roasted_stock = float(
        RoastedCoffeeLot.objects.filter(
            remaining_kg__gt=0
        ).aggregate(s=Sum('remaining_kg'))['s'] or 0)

    # Tier 3: Packaged stock (available bags * weight)
    from django.db.models import F as DashF
    total_finished_stock = float(
        PackagedProductStock.objects.filter(
            quantity_available__gt=0
        ).aggregate(s=Sum('total_kg'))['s'] or 0)

    total_inventory = round(
        total_green_bean + total_roasted_stock + total_finished_stock, 1)

    # ── 2. Export Info Box ──
    month_orders = SalesOrder.objects.filter(
        order_date__gte=month_start, order_date__lte=month_end)
    month_items = SalesOrderItem.objects.filter(
        order__order_date__gte=month_start,
        order__order_date__lte=month_end)

    total_export_kg = float(
        month_items.aggregate(s=Sum('total_kg'))['s'] or 0)
    total_export_orders = month_orders.count()
    total_export_items = month_items.aggregate(
        s=Sum('quantity'))['s'] or 0

    # ── 3. Personnel Productivity ──
    perf = get_roaster_performance(month_start, month_end)
    total_roasted_month_kg = sum(p['total_roasted_kg'] for p in perf)
    avg_yield = 0
    if perf:
        avg_yield = round(
            100 - sum(p['avg_loss_percent'] for p in perf) / len(perf), 1)
    total_batches = sum(p['total_batch_count'] for p in perf)

    # Total roasting time (minutes)
    total_roast_minutes = RoastBatch.objects.filter(
        roast_date__gte=month_start, roast_date__lte=month_end
    ).aggregate(s=Sum('roast_duration'))['s'] or 0
    total_roast_hours = round(total_roast_minutes / 60, 1)

    # ── 4. Machine Capacity ──
    y_filter, m_filter = map(int, filter_month.split('-'))
    machines = get_machine_utilization(
        year=y_filter, month=m_filter)

    # ── 5. Cost Summary ──
    cost_raw = get_monthly_cost_summary(y_filter, m_filter)
    # Pre-format with commas for display
    cost_summary = {
        'grand_total': f"{cost_raw['grand_total']:,.0f}",
        'green_bean_cost': f"{cost_raw['green_bean_cost']:,.0f}",
        'total_production_cost': f"{cost_raw['total_production_cost']:,.0f}",
        'bonus_cost': f"{cost_raw['bonus_cost']:,.0f}",
        'avg_cost_per_kg': f"{cost_raw['avg_cost_per_kg']:,.0f}",
    }

    # ── 6. Overview Chart (30 days) — 3 queries instead of 90 ──
    chart_start = today - timedelta(days=29)

    # Bulk query: daily roasted output
    roasted_by_day = {
        r['day']: float(r['total'])
        for r in RoastBatch.objects.filter(
            roast_date__gte=chart_start, roast_date__lte=today
        ).values(day=TruncDay('roast_date')).annotate(total=Sum('roasted_output_kg'))
    }

    # Bulk query: daily exported
    exported_by_day = {
        r['day']: float(r['total'])
        for r in SalesOrderItem.objects.filter(
            order__order_date__gte=chart_start, order__order_date__lte=today
        ).values(day=TruncDay('order__order_date')).annotate(total=Sum('total_kg'))
    }

    # Bulk query: daily green bean import
    green_by_day = {
        r['day']: float(r['total'])
        for r in GreenBeanLot.objects.filter(
            import_date__gte=chart_start, import_date__lte=today
        ).values(day=TruncDay('import_date')).annotate(total=Sum('quantity_kg'))
    }

    chart_labels = []
    chart_green = []
    chart_roasted = []
    chart_exported = []
    for i in range(29, -1, -1):
        d = today - timedelta(days=i)
        chart_labels.append(d.strftime('%d/%m'))
        chart_roasted.append(roasted_by_day.get(d, 0))
        chart_exported.append(exported_by_day.get(d, 0))
        chart_green.append(green_by_day.get(d, 0))

    return render(request, 'dashboard/dashboard.html', {
        'filter_month': filter_month,
        'month_choices': month_choices,
        # Inventory
        'total_inventory': total_inventory,
        'total_green_bean': total_green_bean,
        'total_roasted_stock': total_roasted_stock,
        'total_finished_stock': total_finished_stock,
        # Export
        'total_export_kg': total_export_kg,
        'total_export_orders': total_export_orders,
        'total_export_items': total_export_items,
        # Personnel
        'perf': perf,
        'total_roasted_month_kg': total_roasted_month_kg,
        'avg_yield': avg_yield,
        'total_batches': total_batches,
        'total_roast_hours': total_roast_hours,
        # Machines
        'machines': machines,
        # Cost
        'cost_summary': cost_summary,
        'cost_chart_labels': json.dumps(['Nguyên liệu', 'Điện nước & Khác', 'Thưởng']),
        'cost_chart_values': json.dumps([
            float(cost_raw['green_bean_cost']),
            float(cost_raw['total_production_cost']),
            float(cost_raw['bonus_cost']),
        ]),
        # Chart
        'chart_labels': json.dumps(chart_labels),
        'chart_green': json.dumps(chart_green),
        'chart_roasted': json.dumps(chart_roasted),
        'chart_exported': json.dumps(chart_exported),
    })
