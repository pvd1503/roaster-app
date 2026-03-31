from datetime import date, datetime, timedelta
from decimal import Decimal
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction
from django.db.models import Sum, Count, Avg
from django.utils import timezone

from rest_framework import viewsets, generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from accounts.permissions import (
    IsAdmin, IsAdminOrManager, NoCostAccessForRoaster,
    RoasterOwnBatchOnly, IsAdminOrManagerOrReadOnly
)

from .models import (
    GreenBeanLot, Machine, RoastBatch, ProductionCost,
    InventoryLedger, BatchGreenBeanUsage,
    InternalCustomer, SalesOrder, SalesOrderItem,
    FinishedProduct, StoreOrder, StoreOrderItem,
    ProductMapping, Product, ProductVariant,
    Recipe, RecipeItem
)
from .serializers import (
    GreenBeanLotSerializer, MachineSerializer, RoastBatchSerializer,
    RoastBatchCreateSerializer, ProductionCostSerializer,
    InventoryLedgerSerializer
)
from .services.fifo_engine import InsufficientStockError, record_green_bean_import
from .services.cost_engine import calculate_batch_cost, get_monthly_cost_summary
from .services.performance_engine import get_roaster_performance
from .services.machine_engine import get_machine_utilization
from .services.qr_service import generate_qr_code


# ═══════════════════════════════════════════════════════════════
# API ViewSets
# ═══════════════════════════════════════════════════════════════

class GreenBeanLotViewSet(viewsets.ModelViewSet):
    queryset = GreenBeanLot.objects.all()
    serializer_class = GreenBeanLotSerializer
    permission_classes = [IsAuthenticated, IsAdminOrManagerOrReadOnly]
    
    def perform_create(self, serializer):
        lot = serializer.save()
        record_green_bean_import(lot)


class MachineViewSet(viewsets.ModelViewSet):
    queryset = Machine.objects.all()
    serializer_class = MachineSerializer
    permission_classes = [IsAuthenticated, IsAdminOrManagerOrReadOnly]


class RoastBatchViewSet(viewsets.ModelViewSet):
    serializer_class = RoastBatchSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        qs = RoastBatch.objects.select_related('machine', 'roaster')
        if self.request.user.role == 'roaster':
            qs = qs.filter(roaster=self.request.user)
        return qs
    
    def get_serializer_class(self):
        if self.action == 'create':
            return RoastBatchCreateSerializer
        return RoastBatchSerializer
    
    def create(self, request, *args, **kwargs):
        from roasting.models import InventoryItem as CatalogItem
        from roasting.services.stock_service import (
            deduct_catalog_green, add_catalog_roasted,
            InsufficientStockError as CatalogStockError)

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            batch = serializer.save()

            # Catalog deduction
            catalog_item = CatalogItem.objects.filter(
                name=batch.green_coffee_source,
                category_name='Cà Phê Nhân Xanh',
            ).first()

            if catalog_item:
                deduct_catalog_green(catalog_item.id, batch.green_bean_used_kg, batch)
                roasted_name = batch.roasted_product_name or RoastBatch.convert_green_to_roasted(batch.green_coffee_source)
                add_catalog_roasted(roasted_name, batch.roasted_output_kg, batch, catalog_item)

            generate_qr_code(batch)
            return Response(
                RoastBatchSerializer(batch).data,
                status=status.HTTP_201_CREATED
            )
        except (InsufficientStockError, CatalogStockError) as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )


class ProductionCostViewSet(viewsets.ModelViewSet):
    queryset = ProductionCost.objects.all()
    serializer_class = ProductionCostSerializer
    permission_classes = [IsAuthenticated, NoCostAccessForRoaster]


class InventoryLedgerViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = InventoryLedger.objects.all()
    serializer_class = InventoryLedgerSerializer
    permission_classes = [IsAuthenticated, IsAdminOrManagerOrReadOnly]


# ═══════════════════════════════════════════════════════════════
# API Endpoints — Performance, Utilization, Cost, Dashboard
# ═══════════════════════════════════════════════════════════════

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def roaster_performance_api(request):
    """GET /api/roaster-performance?start_date=&end_date="""
    start = request.query_params.get('start_date')
    end = request.query_params.get('end_date')
    
    if not start or not end:
        today = timezone.now().date()
        start = today - timedelta(days=30)
        end = today
    else:
        start = date.fromisoformat(start)
        end = date.fromisoformat(end)
    
    data = get_roaster_performance(start, end)
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def machine_utilization_api(request):
    """GET /api/machine-utilization?machine_id=&date="""
    machine_id = request.query_params.get('machine_id')
    target_date = request.query_params.get('date')
    year = request.query_params.get('year')
    month = request.query_params.get('month')
    
    if target_date:
        target_date = date.fromisoformat(target_date)
    if year:
        year = int(year)
    if month:
        month = int(month)
    
    data = get_machine_utilization(machine_id, target_date, year, month)
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated, NoCostAccessForRoaster])
def batch_cost_api(request, batch_id):
    """GET /api/batch-cost/<batch_id>/"""
    try:
        data = calculate_batch_cost(batch_id)
        return Response(data)
    except RoastBatch.DoesNotExist:
        return Response({'error': 'Batch not found'}, status=404)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dashboard_summary_api(request):
    """GET /api/dashboard-summary/ — aggregated dashboard data."""
    today = timezone.now().date()
    month_start = today.replace(day=1)
    
    # Inventory summary
    total_green_bean = GreenBeanLot.objects.aggregate(
        total=Sum('remaining_quantity_kg')
    )['total'] or Decimal('0')
    
    total_roasted_month = RoastBatch.objects.filter(
        roast_date__gte=month_start, roast_date__lte=today
    ).aggregate(total=Sum('roasted_output_kg'))['total'] or Decimal('0')
    
    # 30-day inventory trend
    inventory_trend = []
    for i in range(30):
        d = today - timedelta(days=29 - i)
        imported = GreenBeanLot.objects.filter(
            import_date__lte=d
        ).aggregate(total=Sum('quantity_kg'))['total'] or Decimal('0')
        used = InventoryLedger.objects.filter(
            type='OUT', created_at__date__lte=d
        ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
        inventory_trend.append({
            'date': str(d),
            'stock_kg': float(imported - used)
        })
    
    # Roaster performance (this month)
    performance = get_roaster_performance(month_start, today)
    
    # Machine utilization (today)
    utilization = get_machine_utilization(date=today)
    
    # Cost summary (this month)
    cost_summary = {}
    if request.user.role != 'roaster':
        cost_summary = get_monthly_cost_summary(today.year, today.month)
    
    # Recent batches
    recent_batches = RoastBatchSerializer(
        RoastBatch.objects.select_related('machine', 'roaster')[:5],
        many=True
    ).data
    
    return Response({
        'total_green_bean_kg': float(total_green_bean),
        'total_roasted_month_kg': float(total_roasted_month),
        'inventory_trend': inventory_trend,
        'roaster_performance': performance,
        'machine_utilization': utilization,
        'cost_summary': cost_summary,
        'recent_batches': recent_batches,
    })


# ═══════════════════════════════════════════════════════════════
# Template Views
# ═══════════════════════════════════════════════════════════════

@login_required
def green_bean_list_view(request):
    lots = GreenBeanLot.objects.all()
    total_stock = lots.aggregate(total=Sum('remaining_quantity_kg'))['total'] or 0
    return render(request, 'roasting/green_bean_list.html', {
        'lots': lots, 'total_stock': total_stock
    })


@login_required
def green_bean_create_view(request):
    if request.user.role == 'roaster':
        messages.error(request, 'Bạn không có quyền truy cập.')
        return redirect('green_bean_list')
    
    if request.method == 'POST':
        try:
            lot = GreenBeanLot.objects.create(
                origin=request.POST['origin'],
                supplier=request.POST['supplier'],
                lot_code=request.POST['lot_code'],
                import_date=request.POST['import_date'],
                quantity_kg=Decimal(request.POST['quantity_kg']),
                remaining_quantity_kg=Decimal(request.POST['quantity_kg']),
                price_per_kg=Decimal(request.POST['price_per_kg']),
            )
            record_green_bean_import(lot)
            messages.success(request, f'Đã nhập lô {lot.lot_code} thành công!')
            return redirect('green_bean_list')
        except Exception as e:
            messages.error(request, f'Lỗi: {str(e)}')
    
    return render(request, 'roasting/green_bean_form.html')


def _fmt(v, d=1):
    """Format number for display."""
    return f"{float(v):,.{d}f}"


def _yield_badge(val):
    """Return pre-formatted yield badge HTML."""
    v = round(float(val or 0), 1)
    if v <= 0:
        return '-'
    if v >= 80:
        cls = 'badge-success'
    elif v >= 70:
        cls = 'badge-warning'
    else:
        cls = 'badge-danger'
    return f'<span class="badge {cls}">{v}%</span>'


@login_required
def unified_roast_view(request):
    """Unified Roasting Dashboard — monthly KPIs, chart, reports."""
    import calendar
    import json
    today = timezone.now().date()

    # --- month filter ---
    month_str = request.GET.get('month', '')
    if month_str:
        try:
            y, m = month_str.split('-')
            sel_year, sel_month = int(y), int(m)
        except Exception:
            sel_year, sel_month = today.year, today.month
    else:
        sel_year, sel_month = today.year, today.month

    month_start = today.replace(
        year=sel_year, month=sel_month, day=1)
    last_day = calendar.monthrange(sel_year, sel_month)[1]
    month_end = month_start.replace(day=last_day)
    month_label = month_start.strftime('%m/%Y')

    # month options (last 6 months)
    month_options = []
    for i in range(5, -1, -1):
        m = today.month - i
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        val = f"{y}-{m:02d}"
        lbl = f"Tháng {m:02d}/{y}"
        month_options.append({
            'value': val,
            'label': lbl,
            'selected': (y == sel_year and m == sel_month),
        })

    # --- base queryset ---
    qs = RoastBatch.objects.select_related(
        'machine', 'roaster')
    if request.user.role == 'roaster':
        qs = qs.filter(roaster=request.user)

    # --- monthly KPIs ---
    month_qs = qs.filter(
        roast_date__gte=month_start,
        roast_date__lte=month_end)
    m_agg = month_qs.aggregate(
        total_output=Sum('roasted_output_kg'),
        total_input=Sum('green_bean_used_kg'),
        avg_yield=Avg('yield_percent'),
    )
    month_output = float(m_agg['total_output'] or 0)
    month_input = float(m_agg['total_input'] or 0)
    month_yield = round(float(m_agg['avg_yield'] or 0), 1)
    month_count = month_qs.count()
    bonus_fund = month_output * 4000

    # --- chart: daily data for selected month ---
    chart_labels = []
    chart_output = []
    chart_yield = []
    for day_num in range(1, last_day + 1):
        d = month_start.replace(day=day_num)
        day_qs = qs.filter(roast_date=d)
        day_agg = day_qs.aggregate(
            t_out=Sum('roasted_output_kg'),
            avg_y=Avg('yield_percent'),
        )
        chart_labels.append(d.strftime('%d/%m'))
        chart_output.append(
            round(float(day_agg['t_out'] or 0), 1))
        chart_yield.append(
            round(float(day_agg['avg_y'] or 0), 1))

    # --- report: by roaster (selected month) ---
    report_roasters = list(
        month_qs.values(
            'roaster__username',
            'roaster__first_name',
            'roaster__last_name')
        .annotate(
            cnt=Count('id'),
            t_in=Sum('green_bean_used_kg'),
            t_out=Sum('roasted_output_kg'),
            avg_y=Avg('yield_percent'))
        .order_by('-t_out')
    )
    for r in report_roasters:
        fn = r['roaster__first_name'] or ''
        ln = r['roaster__last_name'] or ''
        r['name'] = (
            f"{fn} {ln}".strip()
            or r['roaster__username'])
        r['f_in'] = _fmt(r['t_in'] or 0)
        r['f_out'] = _fmt(r['t_out'] or 0)
        r['yield_badge'] = _yield_badge(r['avg_y'])

    # --- report: by machine (selected month) ---
    report_machines = list(
        month_qs.values('machine__name')
        .annotate(
            cnt=Count('id'),
            t_in=Sum('green_bean_used_kg'),
            t_out=Sum('roasted_output_kg'),
            avg_y=Avg('yield_percent'))
        .order_by('-t_out')
    )
    for m in report_machines:
        m['f_in'] = _fmt(m['t_in'] or 0)
        m['f_out'] = _fmt(m['t_out'] or 0)
        m['yield_badge'] = _yield_badge(m['avg_y'])

    # --- recent batches (selected month, max 50) ---
    recent = month_qs.order_by('-roast_date', '-id')[:50]
    history = []
    for b in recent:
        rname = ''
        if b.roaster:
            fn = b.roaster.first_name or ''
            ln = b.roaster.last_name or ''
            rname = (
                f"{fn} {ln}".strip()
                or b.roaster.username)
        history.append({
            'id': b.id,
            'code': b.batch_code,
            'date': b.roast_date.strftime('%d/%m/%Y'),
            'date_iso': b.roast_date.isoformat(),
            'machine': (
                b.machine.name if b.machine else ''),
            'roaster': rname,
            'green': b.green_coffee_source or '-',
            'roasted': b.roasted_product_name or '-',
            'f_in': _fmt(b.green_bean_used_kg),
            'f_out': _fmt(b.roasted_output_kg),
            'yield_badge': _yield_badge(
                b.yield_percent),
            'profile': b.profile_name or '-',
            'trace_url': f"/trace/{b.batch_code}/",
        })

    ctx = {
        'month_label': month_label,
        'month_options': month_options,
        'month_output': _fmt(month_output),
        'month_input': _fmt(month_input),
        'month_yield': month_yield,
        'month_count': month_count,
        'bonus_fund': f"{bonus_fund:,.0f}",
        'chart_labels': json.dumps(chart_labels),
        'chart_output': json.dumps(chart_output),
        'chart_yield': json.dumps(chart_yield),
        'report_roasters': report_roasters,
        'report_machines': report_machines,
        'history': history,
    }
    return render(
        request, 'roasting/roast_unified.html', ctx)


@login_required
def roast_batch_create_view(request):
    """Create a roast batch with green coffee selection."""
    machines = Machine.objects.all()
    today = timezone.now().date()

    # ── Green coffee from InventoryItem catalog ──
    from roasting.models import InventoryItem as CatalogItem, StockMovement
    catalog_green = CatalogItem.objects.filter(
        is_active=True,
        category_name='Cà Phê Nhân Xanh',
        current_stock__gt=0,
    )

    green_items = []
    for item in catalog_green:
        green_items.append({
            'id': item.id,
            'product_name': item.name,
            'opening_kg': float(item.current_stock),
            'used_kg': 0,
            'available_kg': float(item.current_stock),
            'f_open': f"{item.current_stock:.2f}",
            'f_used': '0.00',
            'f_avail': f"{item.current_stock:.2f}",
            'source': 'catalog',
        })
    total_stock = sum(g['available_kg'] for g in green_items)

    if request.method == 'POST':
        try:
            from accounts.models import User
            from roasting.services.stock_service import (
                deduct_catalog_green, add_catalog_roasted,
                InsufficientStockError as CatalogStockError)

            if request.user.role == 'roaster':
                roaster = request.user
            else:
                roaster = User.objects.get(
                    id=request.POST['roaster'])

            green_source = request.POST.get(
                'green_coffee_source', '')
            green_used = Decimal(request.POST['green_bean_used_kg'])
            roasted_output = Decimal(request.POST['roasted_output_kg'])

            with transaction.atomic():
                batch = RoastBatch(
                    roast_date=datetime.strptime(
                        request.POST['roast_date'],
                        '%Y-%m-%d').date(),
                    machine_id=request.POST['machine'],
                    roaster=roaster,
                    green_coffee_source=green_source,
                    green_bean_used_kg=green_used,
                    roasted_output_kg=roasted_output,
                    profile_name=request.POST.get(
                        'profile_name', ''),
                    roast_duration=int(
                        request.POST.get('roast_duration', 0)),
                )
                batch.save()

                # ── Deduct from catalog & create StockMovements ──
                catalog_item = CatalogItem.objects.filter(
                    name=green_source,
                    category_name='Cà Phê Nhân Xanh',
                ).first()

                if catalog_item:
                    deduct_catalog_green(catalog_item.id, green_used, batch)

                    roasted_name = batch.roasted_product_name or RoastBatch.convert_green_to_roasted(green_source)
                    add_catalog_roasted(roasted_name, roasted_output, batch, catalog_item)
                else:
                    messages.warning(
                        request,
                        f"Không tìm thấy '{green_source}' trong danh mục kho."
                    )

            # QR code
            generate_qr_code(batch)

            rn = batch.roasted_product_name or 'N/A'
            messages.success(
                request,
                f'\u2705 {batch.batch_code} | '
                f'{green_source} \u2192 {rn} | '
                f'{green_used}\u2192'
                f'{roasted_output}kg | '
                f'Yield: {batch.yield_percent:.1f}%'
            )
            return redirect('batch_list')
        except InsufficientStockError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f'L\u1ed7i: {str(e)}')

    from accounts.models import User
    roasters = User.objects.filter(role='roaster')

    return render(request, 'roasting/batch_form.html', {
        'machines': machines,
        'roasters': roasters,
        'total_stock': f"{total_stock:.1f}",
        'green_items': green_items,
        'today': today,
    })


@login_required
def roast_batch_detail_view(request, pk):
    batch = get_object_or_404(RoastBatch.objects.select_related('machine', 'roaster'), pk=pk)
    if request.user.role == 'roaster' and batch.roaster != request.user:
        messages.error(request, 'Bạn không có quyền xem batch này.')
        return redirect('batch_list')
    
    usages = BatchGreenBeanUsage.objects.filter(batch=batch).select_related('green_bean_lot')
    cost_data = None
    if request.user.role != 'roaster':
        try:
            cost_data = calculate_batch_cost(batch.id)
        except Exception:
            pass
    
    return render(request, 'roasting/batch_detail.html', {
        'batch': batch, 'usages': usages, 'cost_data': cost_data
    })


@login_required
def machine_list_view(request):
    """Machine management dashboard."""
    import calendar
    import json
    today = timezone.now().date()

    # --- month filter ---
    month_str = request.GET.get('month', '')
    if month_str:
        try:
            y, mo = month_str.split('-')
            sel_year, sel_month = int(y), int(mo)
        except Exception:
            sel_year, sel_month = today.year, today.month
    else:
        sel_year, sel_month = today.year, today.month

    month_start = today.replace(
        year=sel_year, month=sel_month, day=1)
    last_day = calendar.monthrange(
        sel_year, sel_month)[1]
    month_end = month_start.replace(day=last_day)
    month_label = month_start.strftime('%m/%Y')

    # month options
    month_options = []
    for i in range(5, -1, -1):
        m = today.month - i
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        val = f"{y}-{m:02d}"
        lbl = f"Tháng {m:02d}/{y}"
        month_options.append({
            'value': val,
            'label': lbl,
            'selected': (
                y == sel_year and m == sel_month),
        })

    machines = Machine.objects.all()
    working_days = 26

    # Per-machine monthly stats
    machine_data = []
    for mc in machines:
        month_qs = RoastBatch.objects.filter(
            machine=mc,
            roast_date__gte=month_start,
            roast_date__lte=month_end)
        agg = month_qs.aggregate(
            total_out=Sum('roasted_output_kg'),
            total_in=Sum('green_bean_used_kg'),
            avg_y=Avg('yield_percent'),
        )
        output = float(agg['total_out'] or 0)
        max_cap = (
            float(mc.max_capacity_per_day_kg)
            * working_days)
        util_pct = (
            round(output / max_cap * 100, 1)
            if max_cap > 0 else 0)
        batch_count = month_qs.count()
        avg_yield = round(
            float(agg['avg_y'] or 0), 1)

        # Last maintenance
        last_maint = mc.maintenance_logs.first()

        machine_data.append({
            'id': mc.id,
            'name': mc.name,
            'image_path': mc.image_path,
            'batch_cap': float(mc.batch_capacity_kg),
            'cycle_min': mc.cycle_time_minutes,
            'daily_hours': mc.daily_hours,
            'color': mc.color,
            'output': _fmt(output),
            'output_raw': output,
            'max_cap': _fmt(max_cap),
            'max_cap_raw': max_cap,
            'util_pct': util_pct,
            'util_pct_css': int(round(util_pct)),
            'batch_count': batch_count,
            'avg_yield': avg_yield,
            'yield_badge': _yield_badge(
                agg['avg_y']),
            'last_maint_date': (
                last_maint.log_date.strftime(
                    '%d/%m/%Y')
                if last_maint else None),
            'last_maint_type': (
                last_maint.get_log_type_display()
                if last_maint else None),
        })

    # Chart: daily output per machine — 1 query instead of machines×days
    from django.db.models.functions import TruncDay
    daily_machine_output = (
        RoastBatch.objects.filter(
            roast_date__gte=month_start,
            roast_date__lte=month_end,
        ).values('machine_id', day=TruncDay('roast_date'))
        .annotate(total=Sum('roasted_output_kg'))
    )
    # Pivot: {(machine_id, date): total}
    dm_map = {
        (r['machine_id'], r['day']): round(float(r['total']), 1)
        for r in daily_machine_output
    }

    chart_labels = []
    chart_datasets = {}
    for mc in machines:
        chart_datasets[mc.id] = {
            'name': mc.name, 'data': []}
    for day_num in range(1, last_day + 1):
        d = month_start.replace(day=day_num)
        chart_labels.append(d.strftime('%d/%m'))
        for mc in machines:
            chart_datasets[mc.id]['data'].append(
                dm_map.get((mc.id, d), 0))

    chart_series = []
    colors = [
        ('rgba(59,130,246,0.7)',
         'rgba(59,130,246,1)'),
        ('rgba(245,158,11,0.7)',
         'rgba(245,158,11,1)'),
    ]
    for idx, mc in enumerate(machines):
        ci = idx % len(colors)
        chart_series.append({
            'label': mc.name,
            'data': chart_datasets[mc.id]['data'],
            'bg': colors[ci][0],
            'border': colors[ci][1],
        })

    # Maintenance logs (last 20)
    from roasting.models import MaintenanceLog
    recent_logs = MaintenanceLog.objects.select_related(
        'machine', 'created_by')[:20]

    ctx = {
        'month_label': month_label,
        'month_options': month_options,
        'machine_data': machine_data,
        'chart_labels': json.dumps(chart_labels),
        'chart_series': json.dumps([{
            'label': s['label'],
            'data': s['data'],
            'backgroundColor': s['bg'],
            'borderColor': s['border'],
        } for s in chart_series]),
        'machine_capacities': json.dumps([
            {'name': mc.name, 'daily_cap': round(float(mc.max_capacity_per_day_kg), 1)}
            for mc in machines
        ]),
        'recent_logs': recent_logs,
        'machines': machines,
    }
    return render(
        request, 'roasting/machine_list.html', ctx)


@login_required
def machine_create_view(request):
    if request.user.role not in ('admin', 'manager'):
        messages.error(
            request, 'Bạn không có quyền truy cập.')
        return redirect('machine_list')
    if request.method == 'POST':
        try:
            Machine.objects.create(
                name=request.POST['name'],
                max_capacity_per_day_kg=Decimal(
                    request.POST[
                        'max_capacity_per_day_kg']),
            )
            messages.success(
                request, 'Đã thêm máy rang thành công!')
            return redirect('machine_list')
        except Exception as e:
            messages.error(request, f'Lỗi: {str(e)}')
    return render(
        request, 'roasting/machine_form.html')


@login_required
def maintenance_log_create(request):
    """Create a maintenance log entry."""
    from roasting.models import MaintenanceLog
    if request.method == 'POST':
        try:
            cost_str = (
                request.POST.get('cost', '0')
                or '0').replace(',', '')
            MaintenanceLog.objects.create(
                machine_id=int(
                    request.POST['machine']),
                log_type=request.POST['log_type'],
                log_date=request.POST['log_date'],
                description=request.POST[
                    'description'],
                cost=Decimal(cost_str),
                quantity=request.POST.get(
                    'quantity', ''),
                created_by=request.user,
            )
            messages.success(
                request,
                'Đã thêm lịch sử bảo trì thành công!')
        except Exception as e:
            messages.error(
                request, f'Lỗi: {str(e)}')
    return redirect('machine_list')


@login_required
def cost_list_view(request):
    if request.user.role == 'roaster':
        messages.error(request, 'Bạn không có quyền truy cập.')
        return redirect('dashboard')
    
    costs = ProductionCost.objects.select_related('related_batch')
    return render(request, 'roasting/cost_list.html', {'costs': costs})


@login_required
def cost_create_view(request):
    if request.user.role == 'roaster':
        messages.error(request, 'Bạn không có quyền truy cập.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        try:
            batch_id = request.POST.get('related_batch') or None
            ProductionCost.objects.create(
                date=request.POST['date'],
                packaging_cost=Decimal(request.POST.get('packaging_cost', 0) or 0),
                electricity_cost=Decimal(request.POST.get('electricity_cost', 0) or 0),
                tool_cost=Decimal(request.POST.get('tool_cost', 0) or 0),
                other_cost=Decimal(request.POST.get('other_cost', 0) or 0),
                related_batch_id=batch_id,
            )
            messages.success(request, 'Đã thêm chi phí thành công!')
            return redirect('cost_list')
        except Exception as e:
            messages.error(request, f'Lỗi: {str(e)}')
    
    batches = RoastBatch.objects.all()[:50]
    return render(request, 'roasting/cost_form.html', {'batches': batches})


def trace_view(request, batch_code):
    """Public QR trace page — no login required."""
    batch = get_object_or_404(
        RoastBatch.objects.select_related('machine', 'roaster'),
        batch_code=batch_code
    )
    usages = BatchGreenBeanUsage.objects.filter(batch=batch).select_related('green_bean_lot')
    return render(request, 'trace/trace.html', {
        'batch': batch, 'usages': usages
    })


# ── Finished Products (Kho Thành Phẩm) ─────────

@login_required
def finished_product_list_view(request):
    """Dashboard for finished products inventory."""
    from roasting.models import (
        FinishedProduct, RoastBatch,
        PackagingRecord)
    import json

    products = FinishedProduct.objects.all()

    # ── Box 1: Unpackaged inventory by name ──
    unpackaged_items = []
    total_unpackaged = 0
    for fp in products.filter(unpackaged_kg__gt=0):
        kg = float(fp.unpackaged_kg)
        total_unpackaged += kg
        unpackaged_items.append({
            'id': fp.id,
            'name': fp.name,
            'code': fp.code,
            'kg': round(kg, 2),
            'blend_type': fp.blend_type,
        })

    # ── Box 2: Packaged inventory by name+bag ──
    packaged_items = []
    total_packaged = 0
    for fp in products:
        packs = fp.packaging_records.all()
        by_bag = {}
        for p in packs:
            key = p.bag_type
            if key not in by_bag:
                by_bag[key] = {
                    'label': p.get_bag_type_display(),
                    'qty': 0, 'kg': 0}
            by_bag[key]['qty'] += p.quantity
            by_bag[key]['kg'] += float(p.total_kg)
        for bt, info in by_bag.items():
            total_packaged += info['kg']
            is_small = bt in ('200g', '125g', '250g')
            sku = (f"CPG-{fp.name}-{bt}"
                   if is_small
                   else f"{fp.name}-{bt}")
            packaged_items.append({
                'sku': sku,
                'product_name': fp.name,
                'bag_label': info['label'],
                'qty': info['qty'],
                'kg': round(info['kg'], 2),
            })

    # ── Packaging dropdown (by product name) ──
    pack_options = []
    for fp in products.filter(unpackaged_kg__gt=0):
        pack_options.append({
            'id': fp.id,
            'name': fp.name,
            'code': fp.code,
            'max_kg': float(fp.unpackaged_kg),
        })

    # ── Full inventory table ──
    product_data = []
    for fp in products:
        packs = fp.packaging_records.select_related('created_by').all()
        pack_rows = {}
        pack_history = []
        for p in packs:
            key = p.bag_type
            if key not in pack_rows:
                is_small = key in (
                    '200g', '125g', '250g')
                sku = (f"CPG-{fp.name}-{key}"
                       if is_small
                       else f"{fp.name}-{key}")
                pack_rows[key] = {
                    'sku': sku,
                    'label': p.get_bag_type_display(),
                    'qty': 0, 'kg': 0}
            pack_rows[key]['qty'] += p.quantity
            pack_rows[key]['kg'] += float(p.total_kg)
            pack_history.append({
                'date': p.packed_date.strftime('%d/%m/%Y'),
                'bag': p.get_bag_type_display(),
                'qty': p.quantity,
                'kg': float(p.total_kg),
                'by': (p.created_by.get_full_name()
                       or p.created_by.username)
                      if p.created_by else '—',
            })
        sources = fp.sources.select_related(
            'roast_batch__roaster',
            'roast_batch__machine').all()
        # Build traceability chain
        trace = []
        for src in sources:
            b = src.roast_batch
            trace.append({
                'batch_code': b.batch_code,
                'roast_date': b.roast_date.strftime('%d/%m/%Y'),
                'green_source': b.green_coffee_source or '—',
                'roasted_name': b.roasted_product_name or '—',
                'roaster': (b.roaster.get_full_name()
                            or b.roaster.username)
                           if b.roaster else '—',
                'machine': b.machine.name if b.machine else '—',
                'pct': float(src.percentage),
                'kg': float(src.kg_used),
                'yield': float(b.yield_percent),
                'duration': b.roast_duration,
            })
        product_data.append({
            'fp': fp,
            'sources': sources,
            'packs': list(pack_rows.values()),
            'packaged_kg': round(fp.packaged_kg, 2),
            'trace': trace,
            'pack_history': pack_history,
            'created_by': (fp.created_by.get_full_name()
                          or fp.created_by.username)
                         if fp.created_by else '—',
        })

    # Available roasted batches for blend form
    raw_batches = (
        RoastBatch.objects
        .filter(roasted_output_kg__gt=0)
        .select_related('machine')
        .order_by('-roast_date'))
    roasted_batches = []
    for b in raw_batches:
        name = (b.roasted_product_name
                or b.green_coffee_source or '')
        if not name:
            name = (f"{b.machine.name} — "
                    f"{b.roast_date.strftime('%d/%m')}")
        roasted_batches.append({
            'id': b.id,
            'label': name,
            'kg': float(b.roasted_output_kg),
            'code': b.batch_code,
        })

    # ── Catalog roasted stock (from InventoryItem) ──
    from roasting.models import InventoryItem as CatalogItem
    from django.db.models import Sum as DSum
    catalog_roasted_qs = CatalogItem.objects.filter(
        is_active=True,
        category_name='Cà Phê Đã Rang',
        current_stock__gt=0,
    )
    catalog_roasted_items = []
    catalog_roasted_total = 0
    for item in catalog_roasted_qs:
        kg = float(item.current_stock)
        catalog_roasted_total += kg
        catalog_roasted_items.append({
            'name': item.name,
            'kg': round(kg, 2),
        })
        # Also add to roasted_batches dropdown
        roasted_batches.append({
            'id': f'cat_{item.id}',
            'label': f'{item.name} (Kiểm Kê)',
            'kg': round(kg, 2),
            'code': f'KK-{item.item_code or item.id}',
            'source': 'catalog',
        })

    ctx = {
        'product_data': product_data,
        'roasted_batches': roasted_batches,
        'total_products': products.count(),
        'total_unpackaged': round(
            total_unpackaged, 2),
        'total_packaged': round(
            total_packaged, 2),
        'unpackaged_items': unpackaged_items,
        'packaged_items': packaged_items,
        'pack_options': pack_options,
        'pack_options_json': json.dumps(
            pack_options),
        # Catalog
        'catalog_roasted_items': catalog_roasted_items,
        'catalog_roasted_total': round(catalog_roasted_total, 2),
    }
    return render(
        request,
        'roasting/finished_product_list.html', ctx)


@login_required
def finished_product_create_view(request):
    """Create a finished product (blend or single
    origin) from roasted batches."""
    from roasting.models import (
        FinishedProduct, FinishedProductSource,
        RoastBatch)

    if request.method != 'POST':
        return redirect('finished_product_list')

    try:
        blend_type = request.POST.get(
            'blend_type', 'single')
        name = request.POST['product_name'].strip()
        total_kg = Decimal(
            request.POST['total_kg'])

        with transaction.atomic():
            if blend_type == 'single':
                batch_id = int(
                    request.POST['single_batch'])
                batch = RoastBatch.objects.get(
                    pk=batch_id)
                if total_kg > batch.roasted_output_kg:
                    messages.error(
                        request,
                        f'Vượt quá! Mẻ chỉ có '
                        f'{batch.roasted_output_kg}kg '
                        f'nhưng nhập {total_kg}kg.')
                    return redirect(
                        'finished_product_list')

                fp = FinishedProduct.objects.create(
                    name=name,
                    blend_type='single',
                    total_kg=total_kg,
                    unpackaged_kg=total_kg,
                    created_by=request.user,
                )
                FinishedProductSource.objects.create(
                    finished_product=fp,
                    roast_batch=batch,
                    percentage=Decimal('100'),
                    kg_used=total_kg,
                )
            else:
                # Blend: validate each batch
                batch_ids = request.POST.getlist(
                    'blend_batch[]')
                percentages = request.POST.getlist(
                    'blend_pct[]')

                # Pre-validate all batches
                sources = []
                for bid, pct in zip(
                        batch_ids, percentages):
                    if not bid or not pct:
                        continue
                    pct_val = Decimal(pct)
                    kg = round(
                        total_kg * pct_val / 100, 2)
                    batch = RoastBatch.objects.get(
                        pk=int(bid))
                    if kg > batch.roasted_output_kg:
                        messages.error(
                            request,
                            f'Vượt quá! {batch.batch_code}'
                            f' chỉ có '
                            f'{batch.roasted_output_kg}kg'
                            f' nhưng cần {kg}kg '
                            f'({pct}%).')
                        return redirect(
                            'finished_product_list')
                    sources.append(
                        (batch, pct_val, kg))

                fp = FinishedProduct.objects.create(
                    name=name,
                    blend_type='blend',
                    total_kg=total_kg,
                    unpackaged_kg=total_kg,
                    created_by=request.user,
                )
                for batch, pct_val, kg in sources:
                    FinishedProductSource.objects.create(
                        finished_product=fp,
                        roast_batch=batch,
                        percentage=pct_val,
                        kg_used=kg,
                    )

        messages.success(
            request,
            f'Đã tạo thành phẩm: {fp.code} — '
            f'{fp.name} ({fp.total_kg} kg)')
    except Exception as e:
        messages.error(
            request, f'Lỗi: {str(e)}')

    return redirect('finished_product_list')


@login_required
def packaging_create_view(request):
    """Package a finished product into bags."""
    from roasting.models import (
        FinishedProduct, PackagingRecord)

    if request.method != 'POST':
        return redirect('finished_product_list')

    try:
        from roasting.services.stock_service import (
            deduct_for_packaging,
            InsufficientStockError as PackStockError)

        fp_id = int(request.POST['finished_product'])
        bag_type = request.POST['bag_type']
        quantity = int(request.POST['bag_quantity'])

        bag_weights = PackagingRecord.BAG_WEIGHTS
        w = bag_weights.get(bag_type, 0)
        needed_kg = Decimal(str(
            round(w * quantity, 2)))

        with transaction.atomic():
            fp = deduct_for_packaging(fp_id, needed_kg)

            PackagingRecord.objects.create(
                finished_product=fp,
                bag_type=bag_type,
                quantity=quantity,
                total_kg=needed_kg,
                packed_date=timezone.localdate(),
                created_by=request.user,
            )

        messages.success(
            request,
            f'Đã đóng gói {quantity} '
            f'{dict(PackagingRecord.BAG_CHOICES).get(bag_type)} '
            f'({needed_kg} kg) cho {fp.name}')
    except PackStockError as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(
            request, f'Lỗi: {str(e)}')

    return redirect('finished_product_list')


# ── Roasted Lot Views (3-Tier Inventory) ─────────

@login_required
def roasted_lot_list_view(request):
    """Dashboard for roasted coffee lots and packaged stock."""
    from roasting.models import (
        RoastedCoffeeLot, RoastedLotSource, PackagedProductStock,
        RoastBatch, Product, ProductVariant)
    import json

    lots = RoastedCoffeeLot.objects.select_related(
        'product', 'created_by').all()

    # Unpackaged lots (remaining > 0)
    unpackaged_items = []
    total_unpackaged = 0
    for lot in lots.filter(remaining_kg__gt=0):
        kg = float(lot.remaining_kg)
        total_unpackaged += kg
        unpackaged_items.append({
            'id': lot.id,
            'name': lot.product.name,
            'code': lot.code,
            'kg': round(kg, 2),
            'blend_type': lot.blend_type,
        })

    # Packaged stock (available > 0)
    packaged_items = []
    total_packaged = 0
    for stock in PackagedProductStock.objects.filter(
            quantity_available__gt=0).select_related('product'):
        kg = float(stock.total_kg)
        total_packaged += kg
        packaged_items.append({
            'id': stock.id,
            'product_name': stock.product.name,
            'bag_label': stock.get_bag_type_display(),
            'qty': stock.quantity_available,
            'kg': round(kg, 2),
            'lot_code': stock.roasted_lot.code,
        })

    # Packaging dropdown (lots with remaining kg)
    pack_options = []
    for lot in lots.filter(remaining_kg__gt=0):
        pack_options.append({
            'id': lot.id,
            'name': lot.product.name,
            'code': lot.code,
            'max_kg': float(lot.remaining_kg),
        })

    # Full lot detail table
    lot_data = []
    for lot in lots:
        sources = lot.sources.select_related(
            'batch__roaster', 'batch__machine').all()
        trace = []
        for src in sources:
            b = src.batch
            trace.append({
                'batch_code': b.batch_code,
                'roast_date': b.roast_date.strftime('%d/%m/%Y'),
                'green_source': b.green_coffee_source or '—',
                'roasted_name': b.roasted_product_name or '—',
                'roaster': (b.roaster.get_full_name()
                            or b.roaster.username)
                           if b.roaster else '—',
                'machine': b.machine.name if b.machine else '—',
                'pct': float(src.percentage),
                'kg': float(src.kg_used),
                'yield': float(b.yield_percent),
                'duration': b.roast_duration,
            })

        pack_stocks = lot.packaged_stocks.select_related('created_by').all()
        pack_history = []
        for ps in pack_stocks:
            pack_history.append({
                'date': ps.packed_date.strftime('%d/%m/%Y'),
                'bag': ps.get_bag_type_display(),
                'qty': ps.quantity_total,
                'kg': float(ps.total_kg),
                'by': (ps.created_by.get_full_name()
                       or ps.created_by.username)
                      if ps.created_by else '—',
            })

        lot_data.append({
            'lot': lot,
            'sources': sources,
            'trace': trace,
            'pack_history': pack_history,
            'packaged_kg': round(lot.packaged_kg, 2),
            'created_by': (lot.created_by.get_full_name()
                          or lot.created_by.username)
                         if lot.created_by else '—',
        })

    # Available roasted batches for the create form
    raw_batches = (
        RoastBatch.objects
        .filter(roasted_output_kg__gt=0)
        .select_related('machine')
        .order_by('-roast_date'))
    roasted_batches = []
    for b in raw_batches:
        name = (b.roasted_product_name
                or b.green_coffee_source or '')
        if not name:
            name = (f"{b.machine.name} — "
                    f"{b.roast_date.strftime('%d/%m')}")
        roasted_batches.append({
            'id': b.id,
            'label': name,
            'kg': float(b.roasted_output_kg),
            'code': b.batch_code,
        })

    # Product catalog for dropdown
    products = Product.objects.filter(is_active=True).order_by('name')

    ctx = {
        'lot_data': lot_data,
        'roasted_batches': roasted_batches,
        'products': products,
        'total_lots': lots.count(),
        'total_unpackaged': round(total_unpackaged, 2),
        'total_packaged': round(total_packaged, 2),
        'unpackaged_items': unpackaged_items,
        'packaged_items': packaged_items,
        'pack_options': pack_options,
        'pack_options_json': json.dumps(pack_options),
    }
    return render(request, 'roasting/roasted_lot_list.html', ctx)


@login_required
def roasted_lot_create_view(request):
    """Create a roasted coffee lot (single or blend) from roast batches.
    total_kg is auto-calculated from source batches — no manual override.
    """
    from roasting.models import RoastBatch, Product
    from roasting.services.stock_service import (
        create_roasted_lot, InsufficientStockError as LotStockError)

    if request.method != 'POST':
        return redirect('roasted_lot_list')

    try:
        blend_type = request.POST.get('blend_type', 'single')
        product_id = int(request.POST['product_id'])
        product = Product.objects.get(pk=product_id)

        # Build sources — total_kg is auto-calculated from sum of kg_used
        sources_data = []
        if blend_type == 'single':
            batch_id = int(request.POST['single_batch'])
            batch = RoastBatch.objects.get(pk=batch_id)
            kg_raw = request.POST.get('total_kg', '').strip()
            kg_used = Decimal(kg_raw) if kg_raw else batch.roasted_output_kg
            sources_data = [(batch, kg_used, Decimal('100'))]
        else:
            batch_ids = request.POST.getlist('blend_batch[]')
            kg_list = request.POST.getlist('blend_kg[]')
            percentages = request.POST.getlist('blend_pct[]')

            for bid, kg, pct in zip(batch_ids, kg_list, percentages):
                if not bid or not kg:
                    continue
                batch = RoastBatch.objects.get(pk=int(bid))
                sources_data.append((
                    batch,
                    Decimal(kg),
                    Decimal(pct) if pct else Decimal('0'),
                ))

        if not sources_data:
            messages.error(request, 'Chưa chọn mẻ rang nguồn.')
            return redirect('roasted_lot_list')

        with transaction.atomic():
            lot = create_roasted_lot(
                product=product,
                blend_type=blend_type,
                sources_data=sources_data,
                user=request.user,
            )

        messages.success(
            request,
            f'Đã tạo lô rang: {lot.code} — '
            f'{product.name} ({lot.total_kg} kg)')
    except LotStockError as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(request, f'Lỗi: {str(e)}')

    return redirect('roasted_lot_list')


@login_required
def packaging_from_lot_view(request):
    """Package a roasted coffee lot into bags → creates PackagedProductStock.
    Deducts both roasted coffee (remaining_kg) and packaging materials from inventory.
    """
    from roasting.models import (
        RoastedCoffeeLot, PackagedProductStock, ProductVariant, Recipe)
    from roasting.services.stock_service import (
        deduct_roasted_for_packaging, deduct_packaging_materials,
        InsufficientStockError as PackStockError)

    if request.method != 'POST':
        return redirect('roasted_lot_list')

    try:
        lot_id = int(request.POST['roasted_lot'])
        bag_type = request.POST['bag_type']
        quantity = int(request.POST['bag_quantity'])

        bag_weights = ProductVariant.BAG_WEIGHTS
        w = bag_weights.get(bag_type, 0)
        needed_kg = Decimal(str(round(w * quantity, 2)))

        with transaction.atomic():
            lot = deduct_roasted_for_packaging(lot_id, needed_kg)

            # Auto-find matching variant
            variant = ProductVariant.objects.filter(
                product=lot.product, bag_type=bag_type
            ).first()

            # Deduct packaging materials (bags, labels, valves, boxes)
            recipe = Recipe.objects.filter(
                product=lot.product, is_active=True
            ).prefetch_related('items').first()

            if recipe:
                deduct_packaging_materials(recipe, quantity, lot.code)

            PackagedProductStock.objects.create(
                roasted_lot=lot,
                product=lot.product,
                variant=variant,
                bag_type=bag_type,
                quantity_total=quantity,
                quantity_available=quantity,
                total_kg=needed_kg,
                packed_date=timezone.localdate(),
                created_by=request.user,
            )

        bag_label = dict(ProductVariant.BAG_CHOICES).get(bag_type, bag_type)
        messages.success(
            request,
            f'Đã đóng gói {quantity} {bag_label} '
            f'({needed_kg} kg) cho {lot.product.name}')
    except PackStockError as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(request, f'Lỗi: {str(e)}')

    return redirect('roasted_lot_list')


# ── Delete Views ─────────────────────────────────

@login_required
def delete_roast_batch_view(request, pk):
    """Delete a roast batch and reverse FIFO + catalog deductions."""
    import json
    from roasting.models import (
        RoastBatch, FinishedProductSource, DeletionLog)
    from roasting.services.fifo_engine import (
        reverse_green_bean_deduction)
    from roasting.services.stock_service import (
        reverse_catalog_deduction)

    if request.method != 'POST':
        return redirect('batch_list')

    if request.user.role not in ('admin', 'manager'):
        messages.error(request, 'Bạn không có quyền xoá.')
        return redirect('batch_list')

    batch = get_object_or_404(RoastBatch, pk=pk)

    # Block if batch is used by any finished product
    linked = FinishedProductSource.objects.filter(
        roast_batch=batch)
    if linked.exists():
        fp_codes = ', '.join(
            s.finished_product.code for s in linked)
        messages.error(
            request,
            f'Không thể xoá! Mẻ {batch.batch_code} '
            f'đang được dùng bởi thành phẩm: '
            f'{fp_codes}. Xoá thành phẩm trước.')
        return redirect('batch_list')

    # Snapshot for audit
    snapshot = {
        'batch_code': batch.batch_code,
        'roast_date': str(batch.roast_date),
        'machine': (batch.machine.name
                    if batch.machine else ''),
        'green_coffee': batch.green_coffee_source,
        'green_bean_used_kg': str(
            batch.green_bean_used_kg),
        'roasted_output_kg': str(
            batch.roasted_output_kg),
    }

    code = batch.batch_code
    green_kg = batch.green_bean_used_kg

    with transaction.atomic():
        # Reverse catalog stock (InventoryItem + StockMovement)
        reverse_catalog_deduction(batch)

        # Reverse FIFO (GreenBeanLot)
        reverse_green_bean_deduction(batch)

        # Log deletion
        DeletionLog.objects.create(
            action='DELETE',
            model_name='RoastBatch',
            record_code=batch.batch_code,
            detail=json.dumps(
                snapshot, ensure_ascii=False),
            deleted_by=request.user,
        )

        batch.delete()

    messages.success(
        request,
        f'🗑️ Đã xoá mẻ {code} và hoàn trả '
        f'{green_kg}kg nhân xanh về tồn kho.')
    return redirect('batch_list')


@login_required
def delete_finished_product_view(request, pk):
    """Delete a finished product."""
    import json
    from roasting.models import (
        FinishedProduct, DeletionLog)

    if request.method != 'POST':
        return redirect('finished_product_list')

    if request.user.role not in ('admin', 'manager'):
        messages.error(request, 'Bạn không có quyền xoá.')
        return redirect('finished_product_list')

    fp = get_object_or_404(FinishedProduct, pk=pk)

    # Snapshot for audit
    sources_data = []
    for s in fp.sources.select_related('roast_batch'):
        sources_data.append({
            'batch_code': s.roast_batch.batch_code,
            'percentage': str(s.percentage),
            'kg_used': str(s.kg_used),
        })
    snapshot = {
        'code': fp.code,
        'name': fp.name,
        'blend_type': fp.blend_type,
        'total_kg': str(fp.total_kg),
        'sources': sources_data,
    }

    DeletionLog.objects.create(
        action='DELETE',
        model_name='FinishedProduct',
        record_code=fp.code,
        detail=json.dumps(
            snapshot, ensure_ascii=False),
        deleted_by=request.user,
    )

    code = fp.code
    name = fp.name
    fp.delete()

    messages.success(
        request,
        f'🗑️ Đã xoá thành phẩm {code} — {name}.')
    return redirect('finished_product_list')


# ── Internal Sales POS ──────────────────────────

@login_required
def sales_pos_view(request):
    """POS-like page for internal sales."""
    from .models import (
        PackagedProductStock, ProductVariant,
        InternalCustomer, SalesOrder, SalesOrderItem)
    from roasting.services.stock_service import (
        deduct_for_shipment,
        InsufficientStockError as ShipStockError)
    from django.db.models import Sum
    import json

    customers = InternalCustomer.objects.filter(is_active=True)

    # Build available stock from PackagedProductStock
    stock_data = []
    for stock in PackagedProductStock.objects.filter(
            quantity_available__gt=0).select_related('product', 'roasted_lot'):
        stock_data.append({
            'stock_id': stock.id,
            'product_name': stock.product.name,
            'lot_code': stock.roasted_lot.code,
            'bag_type': stock.bag_type,
            'bag_label': stock.get_bag_type_display(),
            'available': stock.quantity_available,
            'weight': ProductVariant.BAG_WEIGHTS.get(stock.bag_type, 0),
        })

    if request.method == 'POST':
        customer_id = request.POST.get('customer_id')
        order_date = request.POST.get('order_date',
                                       timezone.localdate().isoformat())
        note = request.POST.get('note', '')
        items_json = request.POST.get('items', '[]')

        try:
            items = json.loads(items_json)
            if not items:
                messages.error(request, 'Chưa có sản phẩm nào trong đơn.')
                return redirect('sales_pos')

            with transaction.atomic():
                customer = InternalCustomer.objects.get(pk=customer_id)
                order = SalesOrder.objects.create(
                    customer=customer,
                    order_date=order_date,
                    note=note,
                    created_by=request.user,
                )
                for item in items:
                    SalesOrderItem.objects.create(
                        order=order,
                        packaged_stock_id=item['stock_id'],
                        bag_type=item['bag_type'],
                        quantity=item['quantity'],
                    )

                # Auto-deduct from PackagedProductStock
                deduct_for_shipment(order)

            messages.success(
                request,
                f'Đã tạo đơn hàng {order.order_code} '
                f'cho {customer.name}.')
            return redirect('sales_invoice', pk=order.pk)
        except ShipStockError as e:
            messages.error(request, str(e))
            return redirect('sales_pos')
        except Exception as e:
            messages.error(request, f'Lỗi tạo đơn: {e}')
            return redirect('sales_pos')

    # ── Dashboard stats ──
    from django.db.models import Count
    from datetime import timedelta
    from calendar import monthrange

    today = timezone.localdate()
    # Month filter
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

    # Build Vietnamese month choices (current + 11 prior)
    month_choices = []
    for offset in range(12):
        m = today.month - offset
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        val = f'{y}-{m:02d}'
        label = f'Tháng {m}/{y}'
        month_choices.append({'value': val, 'label': label})

    month_orders = SalesOrder.objects.filter(
        order_date__gte=month_start, order_date__lte=month_end)
    month_items = SalesOrderItem.objects.filter(
        order__order_date__gte=month_start,
        order__order_date__lte=month_end)

    total_kg_month = month_items.aggregate(
        s=Sum('total_kg'))['s'] or 0
    total_orders_month = month_orders.count()
    total_items_month = month_items.aggregate(
        s=Sum('quantity'))['s'] or 0

    # Per-store breakdown this month with latest order info
    store_breakdown_raw = (
        month_items
        .values('order__customer__id', 'order__customer__name')
        .annotate(
            kg=Sum('total_kg'),
            orders=Count('order', distinct=True))
        .order_by('-kg')
    )
    store_breakdown = []
    max_kg = 0
    for s in store_breakdown_raw:
        if float(s['kg']) > max_kg:
            max_kg = float(s['kg'])
        # Get latest order for this customer
        latest = SalesOrder.objects.filter(
            customer_id=s['order__customer__id'],
            order_date__gte=month_start,
            order_date__lte=month_end
        ).order_by('-order_date', '-created_at').first()
        latest_kg = 0
        latest_date = ''
        if latest:
            latest_kg = float(
                latest.items.aggregate(s=Sum('total_kg'))['s'] or 0)
            latest_date = latest.order_date.strftime('%d/%m')
        store_breakdown.append({
            'name': s['order__customer__name'],
            'kg': float(s['kg']),
            'orders': s['orders'],
            'latest_kg': latest_kg,
            'latest_date': latest_date,
        })

    # 30-day trend
    trend_labels = []
    trend_values = []
    for i in range(29, -1, -1):
        d = today - timedelta(days=i)
        trend_labels.append(d.strftime('%d/%m'))
        day_kg = SalesOrderItem.objects.filter(
            order__order_date=d
        ).aggregate(s=Sum('total_kg'))['s'] or 0
        trend_values.append(float(day_kg))

    return render(request, 'roasting/sales_pos.html', {
        'customers': customers,
        'stock_data': json.dumps(stock_data),
        'stock_list': stock_data,
        'today': today.isoformat(),
        'filter_month': filter_month,
        'total_kg_month': float(total_kg_month),
        'total_orders_month': total_orders_month,
        'total_items_month': total_items_month,
        'store_breakdown': store_breakdown,
        'max_store_kg': max_kg,
        'trend_labels': json.dumps(trend_labels),
        'trend_values': json.dumps(trend_values),
        'month_choices': month_choices,
    })


@login_required
def sales_order_list_view(request):
    """List all sales orders."""
    orders = SalesOrder.objects.select_related(
        'customer', 'created_by'
    ).prefetch_related('items__finished_product').all()
    return render(request, 'roasting/sales_order_list.html', {
        'orders': orders,
    })


@login_required
def sales_invoice_view(request, pk):
    """View/print invoice for a sales order."""
    order = get_object_or_404(
        SalesOrder.objects.select_related(
            'customer', 'created_by'
        ).prefetch_related('items__finished_product'),
        pk=pk)
    return render(request, 'roasting/sales_invoice.html', {
        'order': order,
    })


@login_required
def sales_order_delete_view(request, pk):
    """Delete a sales order."""
    from .models import SalesOrder, DeletionLog
    order = get_object_or_404(SalesOrder, pk=pk)
    if request.method == 'POST':
        code = order.order_code
        customer = order.customer.name
        # Log deletion
        DeletionLog.objects.create(
            model_name='SalesOrder',
            record_code=code,
            detail={
                'customer': customer,
                'order_date': str(order.order_date),
                'total_kg': float(order.total_kg),
                'items': [
                    {'product': i.finished_product.name,
                     'bag_type': i.bag_type,
                     'quantity': i.quantity,
                     'total_kg': float(i.total_kg)}
                    for i in order.items.all()
                ],
            },
            deleted_by=request.user,
        )
        order.delete()
        messages.success(
            request,
            f'🗑️ Đã xoá đơn hàng {code} — {customer}.')
    return redirect('sales_order_list')


# ═══════════════════════════════════════════════
# ██  NHẬP HÀNG (Goods Receipt)
# ═══════════════════════════════════════════════

@login_required
def goods_receipt_create_view(request):
    """Create a goods receipt with multiple line items."""
    from roasting.models import InventoryItem, GoodsReceipt, GoodsReceiptItem, StockMovement

    items = InventoryItem.objects.filter(is_active=True)
    categories = items.values_list('category_name', flat=True).distinct().order_by('category_name')

    if request.method == 'POST':
        from roasting.services.stock_service import receive_goods

        receipt_date = request.POST.get('receipt_date', str(date.today()))
        supplier = request.POST.get('supplier', '')
        note = request.POST.get('note', '')

        # Parse dynamic item rows
        item_ids = request.POST.getlist('item_id')
        quantities = request.POST.getlist('quantity')
        prices = request.POST.getlist('unit_price')

        try:
            with transaction.atomic():
                receipt = GoodsReceipt(
                    receipt_date=receipt_date,
                    supplier=supplier,
                    note=note,
                    created_by=request.user,
                )
                receipt.save()

                line_count = 0
                skipped = []
                for i in range(len(item_ids)):
                    if not item_ids[i]:
                        continue

                    try:
                        item = InventoryItem.objects.get(id=item_ids[i])
                    except InventoryItem.DoesNotExist:
                        skipped.append(item_ids[i])
                        continue

                    qty = Decimal(quantities[i]) if quantities[i] else Decimal('0')
                    price = Decimal(prices[i]) if prices[i] else Decimal('0')

                    if qty <= 0:
                        continue

                    GoodsReceiptItem.objects.create(
                        receipt=receipt,
                        item=item,
                        quantity=qty,
                        unit_price=price,
                    )

                    receive_goods(item.id, qty, receipt, supplier)
                    line_count += 1

            msg = f'✅ Tạo phiếu {receipt.receipt_code} — {line_count} mặt hàng'
            if skipped:
                msg += f' (bỏ qua {len(skipped)} mặt hàng không tìm thấy)'
            messages.success(request, msg)
        except Exception as e:
            messages.error(request, f'Lỗi tạo phiếu nhập: {str(e)}')

        return redirect('goods_receipt_list')

    return render(request, 'roasting/goods_receipt_form.html', {
        'items': items,
        'categories': list(categories),
        'today': date.today().isoformat(),
    })


@login_required
def goods_receipt_list_view(request):
    """List all goods receipts."""
    from roasting.models import GoodsReceipt
    receipts = GoodsReceipt.objects.prefetch_related('items__item').all()
    return render(request, 'roasting/goods_receipt_list.html', {
        'receipts': receipts,
    })


# ═══════════════════════════════════════════════
# ██  KIỂM KÊ (Stock Reconciliation)
# ═══════════════════════════════════════════════

@login_required
def stock_reconciliation_view(request):
    """Inventory reconciliation: opening + purchases - production - sales = closing."""
    from roasting.models import InventoryItem, StockMovement
    from django.db.models import Q

    # Get filter params
    year = int(request.GET.get('year', date.today().year))
    month = int(request.GET.get('month', date.today().month))
    category = request.GET.get('category', '')

    # Date range for the period
    first_day = date(year, month, 1)
    if month == 12:
        last_day = date(year + 1, 1, 1)
    else:
        last_day = date(year, month + 1, 1)
    prev_day = first_day - timedelta(days=1)

    # Get items, filter by category if specified
    items_qs = InventoryItem.objects.filter(is_active=True)
    if category:
        items_qs = items_qs.filter(category_name=category)

    categories = (InventoryItem.objects
                  .values_list('category_name', flat=True)
                  .distinct().order_by('category_name'))

    # Build reconciliation rows using 2 bulk queries instead of 6×N
    rows = []
    totals = {
        'opening': Decimal('0'),
        'purchase': Decimal('0'),
        'prod_in': Decimal('0'),
        'prod_out': Decimal('0'),
        'internal_sale': Decimal('0'),
        'adjustment': Decimal('0'),
        'closing': Decimal('0'),
    }

    item_ids = list(items_qs.values_list('id', flat=True))

    # Query 1: Opening = pre-period movements (excl OPENING) + all OPENING movements
    pre_period = (
        StockMovement.objects.filter(
            item_id__in=item_ids, movement_date__lt=first_day
        ).exclude(movement_type='OPENING')
        .values('item_id').annotate(s=Sum('quantity'))
    )
    opening_stock = (
        StockMovement.objects.filter(
            item_id__in=item_ids, movement_type='OPENING'
        ).values('item_id').annotate(s=Sum('quantity'))
    )
    pre_map = {r['item_id']: r['s'] for r in pre_period}
    opening_map = {r['item_id']: r['s'] for r in opening_stock}

    # Query 2: In-period movements grouped by item + type
    period_agg = (
        StockMovement.objects.filter(
            item_id__in=item_ids,
            movement_date__gte=first_day,
            movement_date__lt=last_day,
        ).values('item_id', 'movement_type')
        .annotate(s=Sum('quantity'))
    )
    # Pivot: {item_id: {movement_type: sum}}
    period_map = {}
    for r in period_agg:
        period_map.setdefault(r['item_id'], {})[r['movement_type']] = r['s']

    # Build items dict for display
    items_dict = {item.id: item for item in items_qs}

    for item_id in item_ids:
        opening = (pre_map.get(item_id, Decimal('0'))
                   + opening_map.get(item_id, Decimal('0')))
        pm = period_map.get(item_id, {})
        purchase = pm.get('PURCHASE', Decimal('0'))
        prod_in = pm.get('PRODUCTION_IN', Decimal('0'))
        prod_out = abs(pm.get('PRODUCTION_OUT', Decimal('0')))
        internal_sale = abs(pm.get('INTERNAL_SALE', Decimal('0')))
        adjustment = pm.get('ADJUSTMENT', Decimal('0'))

        closing = opening + purchase + prod_in - prod_out - internal_sale + adjustment

        # Skip items with zero activity if no opening stock
        if opening == 0 and purchase == 0 and prod_in == 0 and prod_out == 0 and internal_sale == 0:
            continue

        rows.append({
            'item': items_dict[item_id],
            'opening': opening,
            'purchase': purchase,
            'prod_in': prod_in,
            'prod_out': prod_out,
            'internal_sale': internal_sale,
            'adjustment': adjustment,
            'closing': closing,
        })

        totals['opening'] += opening
        totals['purchase'] += purchase
        totals['prod_in'] += prod_in
        totals['prod_out'] += prod_out
        totals['internal_sale'] += internal_sale
        totals['adjustment'] += adjustment
        totals['closing'] += closing

    # Month list for dropdown
    months = [
        {'value': m, 'label': f'Tháng {m}'}
        for m in range(1, 13)
    ]

    return render(request, 'roasting/stock_reconciliation.html', {
        'rows': rows,
        'totals': totals,
        'year': year,
        'month': month,
        'months': months,
        'categories': list(categories),
        'selected_category': category,
        'period_label': f'Tháng {month}/{year}',
    })


@login_required
def inventory_items_api(request):
    """JSON API for inventory items (used by goods receipt form dropdown)."""
    from roasting.models import InventoryItem
    category = request.GET.get('category', '')
    qs = InventoryItem.objects.filter(is_active=True)
    if category:
        qs = qs.filter(category_name=category)
    data = [
        {
            'id': i.id,
            'item_code': i.item_code,
            'name': i.name,
            'unit_name': i.unit_name,
            'category_name': i.category_name,
            'current_stock': float(i.current_stock),
        }
        for i in qs
    ]
    return JsonResponse(data, safe=False)


# ═══════════════════════════════════════════════
# ██  GTIN Update
# ═══════════════════════════════════════════════

@login_required
@require_POST
def update_gtin_view(request, pk):
    """Update GTIN code for a finished product (AJAX)."""
    fp = get_object_or_404(FinishedProduct, pk=pk)
    gtin = request.POST.get('gtin', '').strip()
    # Validate: GTIN should be 8-14 digits or empty
    if gtin and (not gtin.isdigit() or len(gtin) < 8 or len(gtin) > 14):
        return JsonResponse(
            {'error': 'Mã GTIN phải là 8-14 chữ số'},
            status=400)
    fp.gtin = gtin
    fp.save(update_fields=['gtin'])
    return JsonResponse({'ok': True, 'gtin': fp.gtin})


# ═══════════════════════════════════════════════
# ██  ĐƠN SẢN XUẤT (Store Orders)
# ═══════════════════════════════════════════════

@login_required
def store_order_list_view(request):
    """List all store purchase orders with filtering."""
    import calendar
    today = timezone.now().date()

    # Month filter
    month_str = request.GET.get('month', '')
    if month_str:
        try:
            y, m = month_str.split('-')
            sel_year, sel_month = int(y), int(m)
        except Exception:
            sel_year, sel_month = today.year, today.month
    else:
        sel_year, sel_month = today.year, today.month

    month_start = today.replace(year=sel_year, month=sel_month, day=1)
    last_day = calendar.monthrange(sel_year, sel_month)[1]
    month_end = month_start.replace(day=last_day)

    # Status filter
    status_filter = request.GET.get('status', '')

    qs = StoreOrder.objects.all()
    if status_filter:
        qs = qs.filter(status=status_filter)
    qs = qs.filter(order_date__gte=month_start, order_date__lte=month_end)

    # Month options (last 6 months)
    month_options = []
    for i in range(5, -1, -1):
        mo = today.month - i
        yr = today.year
        while mo <= 0:
            mo += 12
            yr -= 1
        val = f"{yr}-{mo:02d}"
        lbl = f"Tháng {mo:02d}/{yr}"
        month_options.append({
            'value': val, 'label': lbl,
            'selected': (yr == sel_year and mo == sel_month),
        })

    # Stats
    total_orders = qs.count()
    pending_count = qs.filter(status='pending').count()
    confirmed_count = qs.filter(status='confirmed').count()
    shipped_count = qs.filter(status='shipped').count()

    ctx = {
        'orders': qs,
        'month_options': month_options,
        'filter_month': f"{sel_year}-{sel_month:02d}",
        'status_filter': status_filter,
        'total_orders': total_orders,
        'pending_count': pending_count,
        'confirmed_count': confirmed_count,
        'shipped_count': shipped_count,
    }
    return render(request, 'roasting/store_order_list.html', ctx)


@login_required
def store_order_upload_view(request):
    """Upload PDF → parse → save store orders."""
    from .services.pdf_parser import parse_store_orders_pdf
    import tempfile
    import os

    parsed_orders = None
    pdf_filename = ''

    if request.method == 'POST':
        action = request.POST.get('action', '')

        if action == 'parse':
            # Step 1: Upload & parse PDF for preview
            pdf_file = request.FILES.get('pdf_file')
            if not pdf_file:
                messages.error(request, 'Vui lòng chọn file PDF.')
                return render(request, 'roasting/store_order_upload.html')

            # Save temp file to parse
            suffix = '.pdf'
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                for chunk in pdf_file.chunks():
                    tmp.write(chunk)
                tmp_path = tmp.name

            try:
                parsed_orders = parse_store_orders_pdf(tmp_path)
                # Store temp path and filename in session for step 2
                request.session['_pdf_tmp_path'] = tmp_path
                request.session['_pdf_filename'] = pdf_file.name
                pdf_filename = pdf_file.name

                if not parsed_orders:
                    messages.warning(request, 'Không tìm thấy đơn PO nào trong file.')
            except Exception as e:
                messages.error(request, f'Lỗi đọc PDF: {str(e)}')
                os.unlink(tmp_path)

        elif action == 'save':
            # Step 2: Save parsed orders to database
            import json
            tmp_path = request.session.pop('_pdf_tmp_path', '')
            pdf_filename = request.session.pop('_pdf_filename', '')

            if not tmp_path or not os.path.exists(tmp_path):
                messages.error(request, 'Phiên upload đã hết hạn, vui lòng upload lại.')
                return redirect('store_order_upload')

            try:
                parsed_orders = parse_store_orders_pdf(tmp_path)
                saved_count = 0
                skipped_count = 0

                for po in parsed_orders:
                    # Skip if PO already exists
                    if StoreOrder.objects.filter(po_code=po['po_code']).exists():
                        skipped_count += 1
                        continue

                    # Save PDF file
                    from django.core.files import File
                    order = StoreOrder(
                        po_code=po['po_code'],
                        store_name=po.get('store_name', ''),
                        store_code=po.get('store_code', ''),
                        store_phone=po.get('store_phone', ''),
                        store_address=po.get('store_address', ''),
                        order_date=po.get('order_date') or timezone.localdate(),
                        expected_date=po.get('expected_date'),
                        reference_code=po.get('reference_code', ''),
                        note=po.get('note', ''),
                        status='pending',
                        created_by=request.user,
                    )
                    # Attach PDF
                    with open(tmp_path, 'rb') as f:
                        order.pdf_file.save(pdf_filename, File(f), save=False)
                    order.save()

                    # Save items
                    for item in po.get('items', []):
                        # Auto-match variant by SCM item code
                        variant = ProductVariant.objects.filter(
                            scm_item_code=item['item_code']
                        ).select_related('product').first()

                        StoreOrderItem.objects.create(
                            order=order,
                            item_code=item['item_code'],
                            item_name=item['item_name'],
                            unit=item.get('unit', ''),
                            quantity_requested=item['quantity'],
                            note=item.get('note', ''),
                            matched_variant=variant,
                        )
                    saved_count += 1

                msg = f'✅ Đã lưu {saved_count} đơn PO.'
                if skipped_count > 0:
                    msg += f' ({skipped_count} đơn đã tồn tại, bỏ qua)'
                messages.success(request, msg)

                # Clean up temp file
                os.unlink(tmp_path)
                return redirect('store_order_list')

            except Exception as e:
                messages.error(request, f'Lỗi lưu đơn: {str(e)}')
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)

    return render(request, 'roasting/store_order_upload.html', {
        'parsed_orders': parsed_orders,
        'pdf_filename': pdf_filename,
    })


@login_required
def store_order_detail_view(request, pk):
    """View store order detail + confirm/update status."""
    order = get_object_or_404(StoreOrder, pk=pk)

    if request.method == 'POST':
        action = request.POST.get('action', '')

        if action == 'confirm':
            if order.status == 'pending':
                order.status = 'confirmed'
                order.confirmed_at = timezone.now()
                order.save(update_fields=['status', 'confirmed_at'])
                messages.success(request, f'✅ Đã xác nhận đơn {order.po_code}')
            else:
                messages.warning(request, 'Đơn hàng đã được xử lý trước đó.')

        elif action == 'start_production':
            if order.status == 'confirmed':
                order.status = 'in_production'
                order.save(update_fields=['status'])
                messages.success(request, f'🔥 Đã chuyển đơn {order.po_code} sang sản xuất')

        return redirect('store_order_detail', pk=pk)

    return render(request, 'roasting/store_order_detail.html', {
        'order': order,
    })


@login_required
def production_plan_view(request, pk):
    """Show production plan for store order(s) — material requirements + roast suggestions.
    Supports combining multiple POs via ?combine=id1,id2,...
    """
    from roasting.services.production_planner import calculate_production_plan

    order = get_object_or_404(StoreOrder, pk=pk)
    if order.status not in ('confirmed', 'in_production'):
        messages.warning(request, 'Chỉ có thể xem kế hoạch khi đơn đã xác nhận.')
        return redirect('store_order_detail', pk=pk)

    # Support multi-PO: ?combine=5,6,7
    combine_str = request.GET.get('combine', '')
    if combine_str:
        try:
            order_ids = [int(x.strip()) for x in combine_str.split(',') if x.strip()]
            if pk not in order_ids:
                order_ids.insert(0, pk)
        except ValueError:
            order_ids = [pk]
    else:
        order_ids = [pk]

    plan = calculate_production_plan(order_ids)

    # Available POs to combine with
    combinable_orders = StoreOrder.objects.filter(
        status__in=('confirmed', 'in_production')
    ).exclude(pk=pk).order_by('-order_date')

    return render(request, 'roasting/production_plan.html', {
        'order': order,
        'plan': plan,
        'combinable_orders': combinable_orders,
        'combined_ids': ','.join(str(x) for x in order_ids),
    })


@login_required
def store_order_ship_view(request, pk):
    """Ship a store order — creates a linked SalesOrder.
    Uses ProductMapping for smart suggestions."""
    import json

    order = get_object_or_404(StoreOrder, pk=pk)

    if order.status == 'shipped':
        messages.info(request, 'Đơn hàng này đã được xuất.')
        return redirect('store_order_invoice', pk=pk)

    # Get available stock from PackagedProductStock (FIFO order)
    from roasting.models import PackagedProductStock as PPS
    stock_list = []
    bag_choices_dict = dict(ProductVariant.BAG_CHOICES)
    for stock in PPS.objects.filter(
            quantity_available__gt=0
    ).select_related('product', 'roasted_lot').order_by('packed_date', 'created_at'):
        stock_list.append({
            'stock_id': stock.id,
            'product_name': stock.product.name,
            'product_id': stock.product_id,
            'lot_code': stock.roasted_lot.code,
            'bag_type': stock.bag_type,
            'bag_label': stock.get_bag_type_display(),
            'available': stock.quantity_available,
            'weight': ProductVariant.BAG_WEIGHTS.get(stock.bag_type, 0),
            'packed_date': stock.packed_date.strftime('%d/%m/%Y'),
        })

    # Build suggestions from ProductMapping (now maps to Product)
    suggestions = []
    unmapped_items = []
    for item in order.items.all():
        mapping = ProductMapping.objects.filter(
            scm_item_code=item.item_code
        ).select_related('product').first()

        if mapping and mapping.product:
            # Find matching stock by product + bag_type
            matching_stock = next(
                (s for s in stock_list
                 if s['product_id'] == mapping.product_id
                 and s['bag_type'] == mapping.bag_type),
                None
            )
            suggestions.append({
                'po_item_code': item.item_code,
                'po_item_name': item.item_name,
                'po_qty': float(item.quantity_requested),
                'po_unit': item.unit,
                'stock_id': matching_stock['stock_id'] if matching_stock else None,
                'product_name': mapping.product.name,
                'product_id': mapping.product_id,
                'bag_type': mapping.bag_type,
                'bag_label': bag_choices_dict.get(mapping.bag_type, ''),
                'available': matching_stock['available'] if matching_stock else 0,
                'weight': ProductVariant.BAG_WEIGHTS.get(mapping.bag_type, 0),
                'mapped': True,
            })
        else:
            unmapped_items.append({
                'item_code': item.item_code,
                'item_name': item.item_name,
                'quantity': float(item.quantity_requested),
                'unit': item.unit,
            })

    customers = InternalCustomer.objects.filter(is_active=True)

    if request.method == 'POST':
        try:
            # Save new mappings if provided
            mappings_json = request.POST.get('mappings', '[]')
            new_mappings = json.loads(mappings_json)

            items_json = request.POST.get('items', '[]')
            cart_items = json.loads(items_json)

            if not cart_items:
                messages.error(request, 'Chưa có sản phẩm nào!')
                return redirect('store_order_ship', pk=pk)

            from roasting.services.stock_service import (
                deduct_for_shipment,
                InsufficientStockError as ShipStockError)

            with transaction.atomic():
                for mp in new_mappings:
                    if mp.get('product_id') and mp.get('item_code'):
                        ProductMapping.objects.update_or_create(
                            scm_item_code=mp['item_code'],
                            defaults={
                                'scm_item_name': mp.get('item_name', ''),
                                'product_id': mp['product_id'],
                                'bag_type': mp.get('bag_type', ''),
                            }
                        )

                # Customer
                customer_id = request.POST.get('customer_id')
                if not customer_id:
                    customer, _ = InternalCustomer.objects.get_or_create(
                        name=order.store_name,
                        defaults={'region': 'HCM'},
                    )
                else:
                    customer = InternalCustomer.objects.get(id=customer_id)

                # Create SalesOrder
                sales_order = SalesOrder(
                    customer=customer,
                    order_date=timezone.localdate(),
                    note=f'Xuất theo đơn PO {order.po_code}',
                    created_by=request.user,
                )
                sales_order.save()

                for ci in cart_items:
                    SalesOrderItem.objects.create(
                        order=sales_order,
                        packaged_stock_id=ci['stock_id'],
                        bag_type=ci['bag_type'],
                        quantity=ci['quantity'],
                    )

                # Auto-deduct from PackagedProductStock
                deduct_for_shipment(sales_order)

                # Link and update store order
                order.status = 'shipped'
                order.shipped_at = timezone.now()
                order.sales_order = sales_order
                order.save(update_fields=['status', 'shipped_at', 'sales_order'])

                # Update shipped quantities on PO items (allowed on locked orders)
                for ci in cart_items:
                    stock = PPS.objects.get(id=ci['stock_id'])
                    mapped_codes = ProductMapping.objects.filter(
                        product=stock.product, bag_type=ci['bag_type']
                    ).values_list('scm_item_code', flat=True)

                    matching_items = order.items.filter(
                        item_code__in=mapped_codes
                    )
                    for soi in matching_items:
                        w = ProductVariant.BAG_WEIGHTS.get(ci['bag_type'], 0)
                        soi.quantity_shipped += Decimal(str(ci['quantity'] * w))
                        soi.save(update_fields=['quantity_shipped'])

            messages.success(request, f'Đã xuất hàng cho đơn {order.po_code}')
            return redirect('store_order_invoice', pk=pk)

        except ShipStockError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f'Lỗi xuất hàng: {str(e)}')

    return render(request, 'roasting/store_order_ship.html', {
        'order': order,
        'stock_list': stock_list,
        'customers': customers,
        'suggestions': suggestions,
        'suggestions_json': json.dumps(suggestions, ensure_ascii=False),
        'unmapped_items': unmapped_items,
        'unmapped_json': json.dumps(unmapped_items, ensure_ascii=False),
    })


@login_required
def store_order_invoice_view(request, pk):
    """View/print invoice for a shipped store order (PO format)."""
    order = get_object_or_404(StoreOrder, pk=pk)
    sales_order = order.sales_order

    return render(request, 'roasting/store_order_invoice.html', {
        'order': order,
        'sales_order': sales_order,
    })


# ═══════════════════════════════════════════════════════════════
# Product Catalog Views
# ═══════════════════════════════════════════════════════════════

@login_required
def product_catalog_view(request):
    """Product catalog + recipe management — combined view."""
    # Product catalog data
    products = Product.objects.prefetch_related('variants').all()
    total_products = products.count()
    total_variants = ProductVariant.objects.count()
    blend_count = products.filter(product_type='blend').count()
    single_count = products.filter(product_type='single').count()

    # Recipe data
    recipes = (
        Recipe.objects
        .select_related('product', 'variant')
        .prefetch_related('items')
        .all())
    total_recipes = recipes.count()
    active_count = recipes.filter(is_active=True).count()
    inactive_count = total_recipes - active_count
    variants = ProductVariant.objects.select_related('product').all()
    today = timezone.localdate().isoformat()

    # Which tab to show (default: products)
    active_tab = request.GET.get('tab', 'products')

    return render(request, 'roasting/product_catalog.html', {
        'products': products,
        'total_products': total_products,
        'total_variants': total_variants,
        'blend_count': blend_count,
        'single_count': single_count,
        'recipes': recipes,
        'total_recipes': total_recipes,
        'active_count': active_count,
        'inactive_count': inactive_count,
        'variants': variants,
        'today': today,
        'active_tab': active_tab,
    })


@login_required
def product_create_view(request):
    """Create a new product in the catalog."""
    if request.method == 'POST':
        try:
            Product.objects.create(
                name=request.POST['name'],
                product_type=request.POST.get('product_type', 'blend'),
                is_seasonal='is_seasonal' in request.POST,
                is_active='is_active' in request.POST,
                description=request.POST.get('description', ''),
            )
            messages.success(request, f'✅ Đã thêm sản phẩm "{request.POST["name"]}"')
        except Exception as e:
            messages.error(request, f'Lỗi: {str(e)}')
    return redirect('product_catalog')


@login_required
def product_edit_view(request, pk):
    """Edit an existing product."""
    product = get_object_or_404(Product, pk=pk)
    if request.method == 'POST':
        try:
            product.name = request.POST['name']
            product.product_type = request.POST.get('product_type', product.product_type)
            product.is_seasonal = 'is_seasonal' in request.POST
            product.is_active = 'is_active' in request.POST
            product.description = request.POST.get('description', '')
            product.save()
            messages.success(request, f'✅ Đã cập nhật "{product.name}"')
        except Exception as e:
            messages.error(request, f'Lỗi: {str(e)}')
    return redirect('product_catalog')


@login_required
@require_POST
def product_delete_view(request, pk):
    """Delete a product and its variants."""
    if request.user.role not in ('admin', 'manager'):
        messages.error(request, 'Bạn không có quyền xoá.')
        return redirect('product_catalog')
    product = get_object_or_404(Product, pk=pk)
    name = product.name
    product.delete()
    messages.success(request, f'Đã xoá sản phẩm "{name}"')
    return redirect('product_catalog')


@login_required
@require_POST
def product_add_variant_view(request, pk):
    """Add a variant (SKU) to an existing product."""
    product = get_object_or_404(Product, pk=pk)
    bag_type = request.POST.get('bag_type', '')
    scm_item_code = request.POST.get('scm_item_code', '').strip()
    gtin = request.POST.get('gtin', '').strip()
    scm_item_name = request.POST.get('scm_item_name', '').strip()

    if not bag_type:
        messages.error(request, 'Vui lòng chọn quy cách.')
        return redirect('product_catalog')

    # Check duplicate
    if ProductVariant.objects.filter(product=product, bag_type=bag_type).exists():
        messages.warning(request, f'{product.name} đã có biến thể {bag_type}.')
        return redirect('product_catalog')

    try:
        ProductVariant.objects.create(
            product=product,
            bag_type=bag_type,
            scm_item_code=scm_item_code,
            scm_item_name=scm_item_name,
            gtin=gtin,
        )
        messages.success(
            request,
            f'✅ Đã thêm biến thể {bag_type} cho "{product.name}"'
        )
    except Exception as e:
        messages.error(request, f'Lỗi: {str(e)}')
    return redirect('product_catalog')


def _parse_scm_name(item_name):
    """Parse SCM item name to extract product name + bag type.

    Patterns:
    - 'Nội bộ_Blend Milk Base_1kg' → ('Blend Milk Base', '1kg')
    - 'CPG_Brazil Vinhal_200gr' → ('Brazil Vinhal', '200g')
    - 'Cà phê đóng gói (CPG_Fine Robusta_200gr)' → ('Fine Robusta', '200g')
    - 'Cà phê Gói (Fine Robusta) 250gr' → ('Fine Robusta', '250g')→'200g'
    - 'Cà phê gói (Costa Rica_Dripbag)' → ('Costa Rica', 'dripbag')
    - 'Hộp_Liberica M'Drak_125gr' → ("Liberica M'Drak", '125g')
    - 'Thi Lv2_Kenya_150gr' → ('Kenya', '125g')  # closest match
    """
    import re
    name = item_name.strip()
    product_name = ''
    bag_type = ''

    # Normalize bag sizes
    def _normalize_bag(raw):
        raw = raw.lower().strip().replace('gr', 'g')
        if raw in ('5kg', '5000g'):
            return '5kg'
        if raw in ('1kg', '1000g'):
            return '1kg'
        if raw in ('200g',):
            return '200g'
        if raw in ('125g',):
            return '125g'
        if 'dripbag' in raw or 'drip' in raw:
            return 'dripbag'
        if raw in ('250g', '250gr', '150g', '150gr', '100g', '100gr'):
            return '200g'  # closest standard
        return ''

    # Pattern 1: "Nội bộ_Name_Size" or "Hộp_Name_Size" or "Thi Lv2_Name_Size"
    m = re.match(r'^(?:Nội bộ|Hộp|Thi Lv\d+)_(.+?)_(\d+\w+)$', name)
    if m:
        product_name = m.group(1).strip()
        bag_type = _normalize_bag(m.group(2))
        return product_name, bag_type

    # Pattern 2: "Cà phê đóng gói (CPG_Name_Size)" or "Cà phê gói (CPG_Name_Size)"
    m = re.search(r'\((?:CPG_)?(.+?)_(\d+\w+)\)', name)
    if m:
        product_name = m.group(1).strip()
        bag_type = _normalize_bag(m.group(2))
        return product_name, bag_type

    # Pattern 3: "Cà phê Gói (Name) Size"
    m = re.search(r'[Gg]ói\s*\((.+?)\)\s*(\d+\w+)?', name)
    if m:
        product_name = m.group(1).strip()
        size = m.group(2) or ''
        bag_type = _normalize_bag(size) if size else ''
        return product_name, bag_type

    # Pattern 4: "Cà phê gói (Name_Dripbag)"
    m = re.search(r'[Gg]ói\s*\((.+?)(?:_[Dd]ripbag)?\)', name)
    if m:
        inner = m.group(1).strip()
        if 'dripbag' in name.lower() or 'Dripbag' in name:
            bag_type = 'dripbag'
            product_name = re.sub(r'_?[Dd]ripbag.*', '', inner).strip()
        else:
            product_name = inner
        return product_name, bag_type

    # Pattern 5: "Nội bộ_Cà phê đóng gói (CPG_Name_Size)"
    m = re.search(r'CPG_(.+?)_(\d+\w+)', name)
    if m:
        product_name = m.group(1).strip()
        bag_type = _normalize_bag(m.group(2))
        return product_name, bag_type

    # Fallback: use full name, no bag type
    product_name = re.sub(r'^(Nội bộ|Hộp|Cà phê|CPG)[_\s]*', '', name).strip()
    return product_name or item_name, bag_type


@login_required
@require_POST
def product_auto_import_view(request):
    """Scan all unmapped PO items and bulk-create Products + Variants."""
    # Find all SCM item codes not yet in any ProductVariant
    existing_codes = set(
        ProductVariant.objects.exclude(scm_item_code='')
        .values_list('scm_item_code', flat=True))

    unmapped_items = (
        StoreOrderItem.objects
        .exclude(item_code__in=existing_codes)
        .values('item_code', 'item_name', 'unit')
        .distinct())

    created_products = 0
    created_variants = 0
    skipped = 0

    for item in unmapped_items:
        code = item['item_code']
        name = item['item_name']

        # Skip non-coffee items (like packaging)
        if 'Phin Giấy' in name or 'Combo' in name:
            skipped += 1
            continue

        product_name, bag_type = _parse_scm_name(name)
        if not product_name:
            skipped += 1
            continue

        # Clean product name
        product_name = product_name.replace('_ ', ' ').replace('_', ' ').strip()

        # Find or create Product
        product = Product.objects.filter(name__iexact=product_name).first()
        if not product:
            # Guess type: blend if name contains 'blend', else single
            ptype = 'blend' if 'blend' in product_name.lower() else 'single'
            product = Product.objects.create(
                name=product_name,
                product_type=ptype,
            )
            created_products += 1

        # Skip if variant already exists for this product + bag
        if bag_type and not ProductVariant.objects.filter(
                product=product, bag_type=bag_type).exists():
            ProductVariant.objects.create(
                product=product,
                bag_type=bag_type,
                scm_item_code=code,
                scm_item_name=name,
            )
            created_variants += 1
        elif bag_type:
            # Variant exists but maybe missing SCM code
            v = ProductVariant.objects.filter(
                product=product, bag_type=bag_type).first()
            if v and not v.scm_item_code:
                v.scm_item_code = code
                v.scm_item_name = name
                v.save()
                created_variants += 1
            else:
                skipped += 1
        else:
            skipped += 1

    # Auto-match existing StoreOrderItems
    matched = 0
    for soi in StoreOrderItem.objects.filter(matched_variant__isnull=True):
        variant = ProductVariant.objects.filter(
            scm_item_code=soi.item_code).first()
        if variant:
            soi.matched_variant = variant
            soi.save()
            matched += 1

    msg = f'✅ Import xong: {created_products} SP mới, {created_variants} biến thể mới'
    if matched:
        msg += f', {matched} đơn hàng đã tự mapping'
    if skipped:
        msg += f' ({skipped} bỏ qua)'
    messages.success(request, msg)
    return redirect('product_catalog')


# ═══════════════════════════════════════════════════════════════
# Recipe Views (Công thức chế biến)
# ═══════════════════════════════════════════════════════════════

@login_required
def recipe_list_view(request):
    """Recipe list — SCM-style grouped table."""
    recipes = (
        Recipe.objects
        .select_related('product', 'variant')
        .prefetch_related('items')
        .all())

    total_recipes = recipes.count()
    active_count = recipes.filter(is_active=True).count()
    inactive_count = total_recipes - active_count

    products = Product.objects.filter(is_active=True)
    variants = ProductVariant.objects.select_related('product').all()
    today = timezone.localdate().isoformat()

    return render(request, 'roasting/recipe_list.html', {
        'recipes': recipes,
        'total_recipes': total_recipes,
        'active_count': active_count,
        'inactive_count': inactive_count,
        'products': products,
        'variants': variants,
        'today': today,
    })


@login_required
def recipe_create_view(request):
    """Create a new recipe."""
    if request.method == 'POST':
        try:
            product = get_object_or_404(Product, pk=request.POST['product_id'])
            variant_id = request.POST.get('variant_id')
            variant = None
            if variant_id:
                variant = ProductVariant.objects.filter(pk=variant_id).first()

            Recipe.objects.create(
                product=product,
                variant=variant,
                effective_date=request.POST.get('effective_date', timezone.localdate()),
                note=request.POST.get('note', ''),
            )
            messages.success(request, f'✅ Đã tạo công thức cho "{product.name}"')
        except Exception as e:
            messages.error(request, f'Lỗi: {str(e)}')
    return redirect('recipe_list')


@login_required
@require_POST
def recipe_add_item_view(request, pk):
    """Add a material item to a recipe."""
    recipe = get_object_or_404(Recipe, pk=pk)
    try:
        RecipeItem.objects.create(
            recipe=recipe,
            material_type=request.POST.get('material_type', 'coffee'),
            material_name=request.POST['material_name'],
            material_code=request.POST.get('material_code', ''),
            quantity=Decimal(request.POST['quantity']),
            unit=request.POST.get('unit', 'Kg'),
        )
        messages.success(request, f'✅ Đã thêm NVL cho "{recipe.product.name}"')
    except Exception as e:
        messages.error(request, f'Lỗi: {str(e)}')
    return redirect('recipe_list')


@login_required
@require_POST
def recipe_delete_view(request, pk):
    """Delete a recipe."""
    if request.user.role not in ('admin', 'manager'):
        messages.error(request, 'Bạn không có quyền xoá.')
        return redirect('recipe_list')
    recipe = get_object_or_404(Recipe, pk=pk)
    name = recipe.product.name
    recipe.delete()
    messages.success(request, f'Đã xoá công thức "{name}"')
    return redirect('recipe_list')


@login_required
@require_POST
def recipe_item_delete_view(request, pk):
    """Delete a recipe item."""
    if request.user.role not in ('admin', 'manager'):
        messages.error(request, 'Bạn không có quyền xoá.')
        return redirect('recipe_list')
    item = get_object_or_404(RecipeItem, pk=pk)
    item.delete()
    messages.success(request, '✅ Đã xoá NVL')
    return redirect('recipe_list')


@login_required
@require_POST
def recipe_toggle_view(request, pk):
    """Toggle recipe active/inactive."""
    recipe = get_object_or_404(Recipe, pk=pk)
    recipe.is_active = not recipe.is_active
    recipe.save()
    status = 'bật' if recipe.is_active else 'tắt'
    messages.success(request, f'Đã {status} công thức "{recipe.product.name}"')
    return redirect('recipe_list')


@login_required
@require_POST
def recipe_import_view(request):
    """Import recipes from SCM Excel file."""
    import openpyxl

    excel_file = request.FILES.get('excel_file')
    if not excel_file:
        messages.error(request, 'Vui lòng chọn file Excel.')
        return redirect('recipe_list')

    try:
        wb = openpyxl.load_workbook(excel_file)
        ws = wb.active

        created_recipes = 0
        created_items = 0
        skipped = 0

        # Group rows by product code (col 1) — same product = same recipe
        current_recipe = None
        current_product_code = None

        for row in ws.iter_rows(min_row=3, values_only=True):
            product_code = row[0]  # Col A: Product Code
            product_name = row[1]  # Col B: Product Name
            material_code = row[3]  # Col D: Material Code
            material_name = row[4]  # Col E: Material Name
            material_unit = row[5]  # Col F: Material Unit
            quantity = row[6]       # Col G: Quantity
            eff_date = row[7]       # Col H: Effective Date

            if not material_name or not quantity:
                skipped += 1
                continue

            # New product group — new recipe
            if product_code and product_code != current_product_code:
                current_product_code = product_code

                # Find product (match by name)
                pname = str(product_name or '').strip()
                product = Product.objects.filter(name__icontains=pname).first()
                if not product:
                    # Try parsing SCM name
                    parsed_name, bag_type = _parse_scm_name(pname)
                    parsed_name = parsed_name.replace('_', ' ').strip()
                    product = Product.objects.filter(name__iexact=parsed_name).first()

                if not product:
                    # Create product
                    ptype = 'blend' if 'blend' in pname.lower() else 'single'
                    product = Product.objects.create(
                        name=pname,
                        product_type=ptype,
                    )

                # Parse effective date
                from datetime import date as dt_date
                if isinstance(eff_date, str):
                    parts = eff_date.split('/')
                    if len(parts) == 3:
                        eff_date = dt_date(int(parts[2]), int(parts[1]), int(parts[0]))
                    else:
                        eff_date = timezone.localdate()
                elif not eff_date:
                    eff_date = timezone.localdate()

                current_recipe = Recipe.objects.create(
                    product=product,
                    effective_date=eff_date,
                )
                created_recipes += 1

            # Add material item
            if current_recipe and material_name:
                # Guess material type
                mname = str(material_name).strip()
                if any(x in mname.lower() for x in ['roasted', 'cà phê', 'coffee', 'arabica', 'robusta']):
                    mtype = 'coffee'
                elif any(x in mname.lower() for x in ['túi', 'hộp', 'cuộn', 'nhãn', 'mpet', 'kraft']):
                    mtype = 'packaging'
                else:
                    mtype = 'other'

                unit = str(material_unit or 'Kg').strip()
                # Normalize unit
                unit_map = {'KG': 'Kg', 'CAI': 'Cái', 'TUI': 'Túi', 'CUON': 'Cuộn', 'HOP': 'Hộp'}
                unit = unit_map.get(unit.upper(), unit)

                RecipeItem.objects.create(
                    recipe=current_recipe,
                    material_type=mtype,
                    material_code=str(material_code or '').strip(),
                    material_name=mname,
                    quantity=Decimal(str(quantity)),
                    unit=unit,
                )
                created_items += 1

        msg = f'✅ Import xong: {created_recipes} công thức, {created_items} NVL'
        if skipped:
            msg += f' ({skipped} dòng bỏ qua)'
        messages.success(request, msg)
    except Exception as e:
        messages.error(request, f'Lỗi import: {str(e)}')

    return redirect('recipe_list')
