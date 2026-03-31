"""
FIFO Inventory Engine
Deducts green beans from the oldest lots first (by import_date).
"""
from decimal import Decimal
from django.db import transaction
from django.db.models import Sum, F
from roasting.models import GreenBeanLot, InventoryLedger, BatchGreenBeanUsage


class InsufficientStockError(Exception):
    """Raised when there's not enough green bean stock."""
    pass


@transaction.atomic
def deduct_green_beans(batch, quantity_kg):
    """
    Deduct green beans using FIFO (oldest import_date first).
    
    Args:
        batch: RoastBatch instance
        quantity_kg: Decimal - amount of green beans to deduct
    
    Returns:
        list of BatchGreenBeanUsage records created
    
    Raises:
        InsufficientStockError: if not enough stock available
    """
    quantity_kg = Decimal(str(quantity_kg))
    
    # Lock and check total available stock
    available_lots = GreenBeanLot.objects.select_for_update().filter(
        remaining_quantity_kg__gt=0
    ).order_by('import_date')

    total_available = available_lots.aggregate(
        total=Sum('remaining_quantity_kg'))['total'] or Decimal('0')
    
    if total_available < quantity_kg:
        raise InsufficientStockError(
            f"Không đủ tồn kho! Cần {quantity_kg}kg, chỉ còn {total_available}kg."
        )
    
    remaining_to_deduct = quantity_kg
    usages = []
    
    for lot in available_lots:
        if remaining_to_deduct <= 0:
            break
        
        # How much to take from this lot
        deduct_from_lot = min(lot.remaining_quantity_kg, remaining_to_deduct)
        
        # Update lot remaining quantity
        lot.remaining_quantity_kg -= deduct_from_lot
        lot.save(update_fields=['remaining_quantity_kg'])
        
        # Record the usage detail
        usage = BatchGreenBeanUsage.objects.create(
            batch=batch,
            green_bean_lot=lot,
            quantity_used_kg=deduct_from_lot,
            price_per_kg=lot.price_per_kg
        )
        usages.append(usage)
        
        # Record in inventory ledger
        InventoryLedger.objects.create(
            type='OUT',
            reference_id=batch.batch_code,
            reference_type='RoastBatch',
            quantity=deduct_from_lot,
            note=f"FIFO xuất kho: Lô {lot.lot_code} → Batch {batch.batch_code}"
        )
        
        remaining_to_deduct -= deduct_from_lot
    
    return usages


def record_green_bean_import(lot):
    """Record a new green bean lot import in the ledger."""
    InventoryLedger.objects.create(
        type='IN',
        reference_id=lot.lot_code,
        reference_type='GreenBeanLot',
        quantity=lot.quantity_kg,
        note=f"Nhập kho: Lô {lot.lot_code} - {lot.origin} từ {lot.supplier}"
    )


def get_total_green_bean_stock():
    """Get total remaining green bean stock in kg."""
    from django.db.models import Sum
    result = GreenBeanLot.objects.aggregate(total=Sum('remaining_quantity_kg'))
    return result['total'] or Decimal('0')


@transaction.atomic
def reverse_green_bean_deduction(batch):
    """
    Reverse the FIFO deduction for a deleted roast batch.
    Returns green beans back to the original lots.
    """
    usages = BatchGreenBeanUsage.objects.filter(
        batch=batch).select_related('green_bean_lot')

    for usage in usages:
        lot = GreenBeanLot.objects.select_for_update().get(pk=usage.green_bean_lot_id)
        lot.remaining_quantity_kg += usage.quantity_used_kg
        lot.save(update_fields=['remaining_quantity_kg'])

        InventoryLedger.objects.create(
            type='IN',
            reference_id=batch.batch_code,
            reference_type='RoastBatch',
            quantity=usage.quantity_used_kg,
            note=(f"↩️ Hoàn trả: Lô {lot.lot_code} "
                  f"← Xoá batch {batch.batch_code} "
                  f"({usage.quantity_used_kg}kg)")
        )

    usages.delete()
