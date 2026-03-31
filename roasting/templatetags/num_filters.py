"""
Custom template filters for number formatting and coffee type detection.
"""
from django import template

register = template.Library()


@register.filter
def fmtnum(value, decimals=1):
    """
    Format a number with commas as thousands separator and period as decimal.
    {{ value|fmtnum:1 }}  => "4,753.7"
    {{ value|fmtnum:0 }}  => "4,754"
    """
    try:
        num = float(value)
        decimals = int(decimals)
        return f"{num:,.{decimals}f}"
    except (ValueError, TypeError):
        return value


@register.filter
def coffee_tag(product_name):
    """
    Detect coffee type from product name prefix.
    Green_A... or Roasted_A... => 'arabica'
    Green_R... or Roasted_R... => 'robusta'
    """
    name = str(product_name)
    if 'Green_A' in name or 'Roasted_A' in name:
        return 'arabica'
    elif 'Green_R' in name or 'Roasted_R' in name:
        return 'robusta'
    return ''
