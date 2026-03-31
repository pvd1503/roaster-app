"""
Machine Utilization Engine
Calculates machine usage percentage based on actual output vs max capacity.
"""
from decimal import Decimal
from django.db.models import Sum
from roasting.models import Machine, RoastBatch


def get_machine_utilization(machine_id=None, date=None, year=None, month=None):
    """
    Calculate machine utilization.
    
    Args:
        machine_id: optional filter for specific machine
        date: specific date for daily utilization
        year, month: for monthly average
    
    Returns:
        list of dicts with utilization data per machine
    """
    machines = Machine.objects.all()
    if machine_id:
        machines = machines.filter(id=machine_id)
    
    results = []
    
    for machine in machines:
        qs = RoastBatch.objects.filter(machine=machine)
        
        if date:
            qs = qs.filter(roast_date=date)
            actual_output = qs.aggregate(total=Sum('roasted_output_kg'))['total'] or Decimal('0')
            utilization = (actual_output / machine.max_capacity_per_day_kg * 100) if machine.max_capacity_per_day_kg > 0 else Decimal('0')
            
            results.append({
                'machine_id': machine.id,
                'machine_name': machine.name,
                'date': str(date),
                'max_capacity_kg': float(machine.max_capacity_per_day_kg),
                'actual_output_kg': float(actual_output),
                'utilization_percent': round(float(utilization), 1),
            })
        
        elif year and month:
            # Monthly average
            import calendar
            days_in_month = calendar.monthrange(year, month)[1]
            qs = qs.filter(roast_date__year=year, roast_date__month=month)
            total_output = qs.aggregate(total=Sum('roasted_output_kg'))['total'] or Decimal('0')
            total_capacity = machine.max_capacity_per_day_kg * days_in_month
            utilization = (total_output / total_capacity * 100) if total_capacity > 0 else Decimal('0')
            
            results.append({
                'machine_id': machine.id,
                'machine_name': machine.name,
                'month': f"{year}-{month:02d}",
                'max_capacity_kg': float(total_capacity),
                'actual_output_kg': float(total_output),
                'utilization_percent': round(float(utilization), 1),
                'days_in_month': days_in_month,
            })
        
        else:
            # Today's utilization by default
            from django.utils import timezone
            today = timezone.now().date()
            qs = qs.filter(roast_date=today)
            actual_output = qs.aggregate(total=Sum('roasted_output_kg'))['total'] or Decimal('0')
            utilization = (actual_output / machine.max_capacity_per_day_kg * 100) if machine.max_capacity_per_day_kg > 0 else Decimal('0')
            
            results.append({
                'machine_id': machine.id,
                'machine_name': machine.name,
                'date': str(today),
                'max_capacity_kg': float(machine.max_capacity_per_day_kg),
                'actual_output_kg': float(actual_output),
                'utilization_percent': round(float(utilization), 1),
            })
    
    return results
