"""
Cost Engine
Calculates batch cost including green bean cost + production costs.
"""
from decimal import Decimal
from roasting.models import RoastBatch, ProductionCost, BatchGreenBeanUsage


def calculate_batch_cost(batch_id):
    """
    Calculate total cost for a roast batch.
    
    Returns:
        dict with green_bean_cost, production_cost_breakdown, total_cost, cost_per_kg
    """
    batch = RoastBatch.objects.get(id=batch_id)
    
    # 1. Green bean cost (from FIFO usage records)
    usages = BatchGreenBeanUsage.objects.filter(batch=batch)
    green_bean_cost = sum(
        usage.quantity_used_kg * usage.price_per_kg for usage in usages
    )
    
    # 2. Production costs linked to this batch or date
    production_costs = ProductionCost.objects.filter(
        related_batch=batch
    )
    
    packaging_cost = sum(c.packaging_cost for c in production_costs)
    electricity_cost = sum(c.electricity_cost for c in production_costs)
    tool_cost = sum(c.tool_cost for c in production_costs)
    bonus_cost = sum(c.bonus_cost for c in production_costs)
    other_cost = sum(c.other_cost for c in production_costs)
    total_production_cost = packaging_cost + electricity_cost + tool_cost + bonus_cost + other_cost
    
    # 3. Total cost
    total_cost = green_bean_cost + total_production_cost
    
    # 4. Cost per kg
    cost_per_kg = Decimal('0')
    if batch.roasted_output_kg and batch.roasted_output_kg > 0:
        cost_per_kg = total_cost / batch.roasted_output_kg
    
    return {
        'batch_code': batch.batch_code,
        'green_bean_cost': float(green_bean_cost),
        'packaging_cost': float(packaging_cost),
        'electricity_cost': float(electricity_cost),
        'tool_cost': float(tool_cost),
        'bonus_cost': float(bonus_cost),
        'other_cost': float(other_cost),
        'total_production_cost': float(total_production_cost),
        'total_cost': float(total_cost),
        'cost_per_kg': float(cost_per_kg),
        'roasted_output_kg': float(batch.roasted_output_kg),
    }


def get_monthly_cost_summary(year, month):
    """
    Get cost summary for a given month.
    
    Returns:
        dict with total costs and breakdown
    """
    costs = ProductionCost.objects.filter(date__year=year, date__month=month)
    
    total_packaging = sum(c.packaging_cost for c in costs)
    total_electricity = sum(c.electricity_cost for c in costs)
    total_tool = sum(c.tool_cost for c in costs)
    total_other = sum(c.other_cost for c in costs)
    total_prod = total_packaging + total_electricity + total_tool + total_other
    
    # Also get green bean cost for the month
    batches = RoastBatch.objects.filter(roast_date__year=year, roast_date__month=month)
    total_green_bean_cost = Decimal('0')
    total_output_kg = Decimal('0')
    
    for batch in batches:
        usages = BatchGreenBeanUsage.objects.filter(batch=batch)
        total_green_bean_cost += sum(u.quantity_used_kg * u.price_per_kg for u in usages)
        total_output_kg += batch.roasted_output_kg
    
    # Bonus = sản lượng rang × 4,000đ/kg
    bonus_cost = float(total_output_kg) * 4000
    
    grand_total = float(total_green_bean_cost) + float(total_prod) + bonus_cost
    avg_cost_per_kg = grand_total / float(total_output_kg) if total_output_kg > 0 else 0
    
    return {
        'year': year,
        'month': month,
        'green_bean_cost': float(total_green_bean_cost),
        'packaging_cost': float(total_packaging),
        'electricity_cost': float(total_electricity),
        'tool_cost': float(total_tool),
        'bonus_cost': bonus_cost,
        'other_cost': float(total_other),
        'total_production_cost': float(total_prod),
        'grand_total': grand_total,
        'total_output_kg': float(total_output_kg),
        'avg_cost_per_kg': avg_cost_per_kg,
    }
