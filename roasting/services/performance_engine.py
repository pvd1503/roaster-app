"""
Roaster Performance Engine
Calculates performance metrics per roaster for a given date range.
"""
from decimal import Decimal
from django.db.models import Sum, Avg, Count, F
from roasting.models import RoastBatch


def get_roaster_performance(start_date, end_date, roaster_id=None):
    """
    Calculate roaster performance for a date range.
    
    Args:
        start_date: date
        end_date: date
        roaster_id: optional - filter for specific roaster
    
    Returns:
        list of dicts per roaster with performance metrics
    """
    qs = RoastBatch.objects.filter(
        roast_date__gte=start_date,
        roast_date__lte=end_date
    )
    
    if roaster_id:
        qs = qs.filter(roaster_id=roaster_id)
    
    results = qs.values(
        'roaster_id',
        'roaster__username',
        'roaster__first_name',
        'roaster__last_name'
    ).annotate(
        total_roasted_kg=Sum('roasted_output_kg'),
        total_green_bean_used_kg=Sum('green_bean_used_kg'),
        avg_loss_percent=Avg('loss_percent'),
        total_batch_count=Count('id'),
    ).order_by('-total_roasted_kg')
    
    # Calculate days in range for avg output per day
    num_days = max((end_date - start_date).days + 1, 1)
    
    performance = []
    for r in results:
        total_roasted = r['total_roasted_kg'] or Decimal('0')
        performance.append({
            'roaster_id': r['roaster_id'],
            'roaster_name': f"{r['roaster__first_name'] or ''} {r['roaster__last_name'] or ''}".strip() or r['roaster__username'],
            'total_roasted_kg': float(total_roasted),
            'total_green_bean_used_kg': float(r['total_green_bean_used_kg'] or 0),
            'avg_loss_percent': round(float(r['avg_loss_percent'] or 0), 2),
            'total_batch_count': r['total_batch_count'],
            'avg_output_per_day': round(float(total_roasted / num_days), 2),
        })
    
    return performance
