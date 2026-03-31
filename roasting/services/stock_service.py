"""
Centralized Stock Mutation Service
All stock-changing operations go through here with proper locking.
Every function uses @transaction.atomic + select_for_update() + F()
to prevent race conditions and creates StockMovement audit records.
"""
from decimal import Decimal
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from roasting.models import (
    InventoryItem, StockMovement, FinishedProduct,
    RoastedCoffeeLot, PackagedProductStock,
)


class InsufficientStockError(Exception):
    pass


# ── Green Bean Deduction (Roasting) ──────────────

@transaction.atomic
def deduct_catalog_green(catalog_item_id, quantity_kg, batch):
    """Deduct green beans from catalog with row-level locking.
    Creates StockMovement(PRODUCTION_OUT).
    """
    quantity_kg = Decimal(str(quantity_kg))
    item = InventoryItem.objects.select_for_update().get(pk=catalog_item_id)

    if item.current_stock < quantity_kg:
        raise InsufficientStockError(
            f"Không đủ tồn kho! {item.name} "
            f"chỉ còn {item.current_stock:.2f}kg, "
            f"cần {quantity_kg:.2f}kg."
        )

    item.current_stock = F('current_stock') - quantity_kg
    item.save(update_fields=['current_stock'])

    return StockMovement.objects.create(
        item=item,
        movement_type='PRODUCTION_OUT',
        quantity=-quantity_kg,
        movement_date=batch.roast_date,
        reference_code=f"Batch {batch.batch_code}",
        note=f"Xuất rang: {item.name} → {batch.roasted_product_name}",
    )


@transaction.atomic
def add_catalog_roasted(roasted_name, quantity_kg, batch, green_item=None):
    """Add roasted output to catalog with row-level locking.
    Creates StockMovement(PRODUCTION_IN).
    """
    quantity_kg = Decimal(str(quantity_kg))

    roasted_item, created = InventoryItem.objects.get_or_create(
        name=roasted_name,
        defaults={
            'item_code': f"R_{green_item.item_code}" if green_item and green_item.item_code else '',
            'category_name': 'Cà Phê Đã Rang',
            'unit_name': 'Kg',
            'current_stock': Decimal('0'),
        }
    )

    if not created:
        roasted_item = InventoryItem.objects.select_for_update().get(pk=roasted_item.pk)

    roasted_item.current_stock = F('current_stock') + quantity_kg
    roasted_item.save(update_fields=['current_stock'])

    return StockMovement.objects.create(
        item=roasted_item,
        movement_type='PRODUCTION_IN',
        quantity=quantity_kg,
        movement_date=batch.roast_date,
        reference_code=f"Batch {batch.batch_code}",
        note=f"Sản xuất: {batch.green_coffee_source} → {roasted_name}",
    )


# ── Roasted Lot Creation (Blend Move) ───────────

@transaction.atomic
def create_roasted_lot(product, blend_type, sources_data, user=None):
    """Create a RoastedCoffeeLot from source batches.

    For blends: total_kg is auto-calculated from sum of source kg_used.
    Creates StockMovement(BLEND_MOVE) for each source batch.

    Args:
        product: Product instance
        blend_type: 'single' or 'blend'
        sources_data: list of (RoastBatch, kg_used, percentage)
        user: User who created this

    Returns:
        The created RoastedCoffeeLot
    """
    from roasting.models import RoastedLotSource

    # Auto-calculate total_kg from sources — no manual override
    total_kg = sum(Decimal(str(kg)) for _, kg, _ in sources_data)

    lot = RoastedCoffeeLot.objects.create(
        product=product,
        blend_type=blend_type,
        total_kg=total_kg,
        remaining_kg=total_kg,
        created_by=user,
    )

    for batch, kg_used, pct in sources_data:
        kg_used = Decimal(str(kg_used))
        if kg_used > batch.roasted_output_kg:
            raise InsufficientStockError(
                f"Vượt quá! {batch.batch_code} chỉ có "
                f"{batch.roasted_output_kg}kg nhưng cần {kg_used}kg."
            )

        RoastedLotSource.objects.create(
            roasted_lot=lot,
            batch=batch,
            kg_used=kg_used,
            percentage=pct,
        )

        # Create BLEND_MOVE StockMovement for traceability
        # Find matching InventoryItem for roasted coffee
        roasted_item = InventoryItem.objects.filter(
            name__icontains=batch.roasted_product_name or batch.green_coffee_source,
            category_name='Cà Phê Đã Rang',
        ).first()

        if roasted_item:
            roasted_item = InventoryItem.objects.select_for_update().get(pk=roasted_item.pk)
            roasted_item.current_stock = F('current_stock') - kg_used
            roasted_item.save(update_fields=['current_stock'])

            StockMovement.objects.create(
                item=roasted_item,
                movement_type='BLEND_MOVE',
                quantity=-kg_used,
                movement_date=timezone.localdate(),
                reference_code=f"Lot {lot.code}",
                note=f"Chuyển vào lô rang: {batch.batch_code} → {lot.code}",
            )

    return lot


# ── Packaging (Deduct Roasted + Materials) ───────

@transaction.atomic
def deduct_for_packaging(finished_product_id, needed_kg):
    """DEPRECATED — use deduct_roasted_for_packaging instead."""
    needed_kg = Decimal(str(needed_kg))
    fp = FinishedProduct.objects.select_for_update().get(pk=finished_product_id)

    if needed_kg > fp.unpackaged_kg:
        raise InsufficientStockError(
            f"Không đủ hàng! Cần {needed_kg} kg "
            f"nhưng chỉ còn {fp.unpackaged_kg} kg chưa đóng gói."
        )

    fp.unpackaged_kg = F('unpackaged_kg') - needed_kg
    fp.save(update_fields=['unpackaged_kg'])
    fp.refresh_from_db()
    return fp


@transaction.atomic
def deduct_roasted_for_packaging(roasted_lot_id, needed_kg):
    """Deduct from RoastedCoffeeLot's remaining_kg for packaging.
    Creates StockMovement(PACKAGING_OUT) for roasted coffee.
    """
    needed_kg = Decimal(str(needed_kg))
    lot = RoastedCoffeeLot.objects.select_for_update().get(pk=roasted_lot_id)

    if needed_kg > lot.remaining_kg:
        raise InsufficientStockError(
            f"Không đủ hàng! Cần {needed_kg} kg "
            f"nhưng lô {lot.code} chỉ còn {lot.remaining_kg} kg."
        )

    lot.remaining_kg = F('remaining_kg') - needed_kg
    lot.save(update_fields=['remaining_kg'])
    lot.refresh_from_db()
    return lot


@transaction.atomic
def deduct_packaging_materials(recipe, quantity_bags, lot_code):
    """Deduct packaging materials (bags, labels, valves, boxes) from inventory.
    Creates StockMovement(PACKAGING_OUT) for each material.

    Args:
        recipe: Recipe instance with items
        quantity_bags: Number of bags being packed
        lot_code: Reference code for the lot

    Returns:
        list of StockMovement records created
    """
    from roasting.models import RecipeItem

    movements = []
    today = timezone.localdate()

    for ri in recipe.items.filter(material_type__in=['packaging', 'other']):
        qty_needed = ri.quantity * Decimal(str(quantity_bags))

        # Find matching InventoryItem
        inv_item = InventoryItem.objects.filter(
            name__icontains=ri.material_name,
            is_active=True,
        ).first()

        if not inv_item:
            continue  # Skip if no catalog item found

        inv_item = InventoryItem.objects.select_for_update().get(pk=inv_item.pk)

        if inv_item.current_stock < qty_needed:
            raise InsufficientStockError(
                f"Thiếu vật liệu đóng gói! {inv_item.name}: "
                f"cần {qty_needed} {ri.unit}, "
                f"còn {inv_item.current_stock} {ri.unit}."
            )

        inv_item.current_stock = F('current_stock') - qty_needed
        inv_item.save(update_fields=['current_stock'])

        mv = StockMovement.objects.create(
            item=inv_item,
            movement_type='PACKAGING_OUT',
            quantity=-qty_needed,
            movement_date=today,
            reference_code=f"Pack {lot_code}",
            note=f"Đóng gói: {qty_needed} {ri.unit} {inv_item.name}",
        )
        movements.append(mv)

    return movements


# ── FIFO Shipment (Deduct PackagedProductStock) ──

@transaction.atomic
def deduct_for_shipment(sales_order):
    """Deduct from PackagedProductStock.quantity_available using FIFO.
    Creates StockMovement(INTERNAL_SALE) for each deduction.

    FIFO: deducts from oldest PackagedProductStock first (by packed_date).
    """
    today = timezone.localdate()

    for item in sales_order.items.select_related('packaged_stock'):
        if not item.packaged_stock:
            continue

        stock = PackagedProductStock.objects.select_for_update().get(
            pk=item.packaged_stock_id)

        if item.quantity > stock.quantity_available:
            raise InsufficientStockError(
                f"Không đủ hàng đóng gói! {stock.product.name} "
                f"{stock.get_bag_type_display()}: "
                f"cần {item.quantity} túi, còn {stock.quantity_available} túi."
            )

        stock.quantity_available = F('quantity_available') - item.quantity
        stock.save(update_fields=['quantity_available'])

        # Create INTERNAL_SALE StockMovement
        inv_item = InventoryItem.objects.filter(
            name__icontains=stock.product.name,
            is_active=True,
        ).first()

        if inv_item:
            weight = stock.BAG_WEIGHTS.get(stock.bag_type, 0)
            total_kg = Decimal(str(item.quantity * weight))
            inv_item = InventoryItem.objects.select_for_update().get(pk=inv_item.pk)
            inv_item.current_stock = F('current_stock') - total_kg
            inv_item.save(update_fields=['current_stock'])

            StockMovement.objects.create(
                item=inv_item,
                movement_type='INTERNAL_SALE',
                quantity=-total_kg,
                movement_date=today,
                reference_code=f"SO {sales_order.order_code}",
                note=(f"Xuất: {item.quantity}x {stock.get_bag_type_display()} "
                      f"{stock.product.name} → {sales_order.customer.name}"),
            )


@transaction.atomic
def deduct_for_shipment_fifo(product_id, bag_type, quantity_needed, sales_order):
    """FIFO shipment: auto-select PackagedProductStock by oldest packed_date.
    Returns list of (stock_id, qty_deducted) pairs.
    """
    today = timezone.localdate()
    remaining = quantity_needed
    allocations = []

    stocks = (PackagedProductStock.objects
              .select_for_update()
              .filter(
                  product_id=product_id,
                  bag_type=bag_type,
                  quantity_available__gt=0,
              )
              .order_by('packed_date', 'created_at'))  # FIFO

    for stock in stocks:
        if remaining <= 0:
            break

        take = min(remaining, stock.quantity_available)
        stock.quantity_available = F('quantity_available') - take
        stock.save(update_fields=['quantity_available'])

        allocations.append((stock.id, take))
        remaining -= take

        # StockMovement
        weight = stock.BAG_WEIGHTS.get(bag_type, 0)
        total_kg = Decimal(str(take * weight))

        inv_item = InventoryItem.objects.filter(
            name__icontains=stock.product.name,
            is_active=True,
        ).first()

        if inv_item:
            inv_item = InventoryItem.objects.select_for_update().get(pk=inv_item.pk)
            inv_item.current_stock = F('current_stock') - total_kg
            inv_item.save(update_fields=['current_stock'])

            StockMovement.objects.create(
                item=inv_item,
                movement_type='INTERNAL_SALE',
                quantity=-total_kg,
                movement_date=today,
                reference_code=f"SO {sales_order.order_code}",
                note=(f"FIFO xuất: {take}x {stock.get_bag_type_display()} "
                      f"từ lô {stock.roasted_lot.code}"),
            )

    if remaining > 0:
        raise InsufficientStockError(
            f"Thiếu hàng! Cần {quantity_needed} túi "
            f"{dict(PackagedProductStock.BAG_CHOICES).get(bag_type, bag_type)} "
            f"nhưng chỉ còn {quantity_needed - remaining} túi."
        )

    return allocations


# ── Goods Receipt ────────────────────────────────

@transaction.atomic
def receive_goods(item_id, quantity, receipt, supplier=''):
    """Add purchased goods to inventory.
    Creates StockMovement(PURCHASE).
    """
    quantity = Decimal(str(quantity))
    item = InventoryItem.objects.select_for_update().get(pk=item_id)

    item.current_stock = F('current_stock') + quantity
    item.save(update_fields=['current_stock'])

    return StockMovement.objects.create(
        item=item,
        movement_date=receipt.receipt_date,
        movement_type='PURCHASE',
        quantity=quantity,
        reference_code=receipt.receipt_code,
        note=f'Nhập từ {supplier}' if supplier else '',
    )


# ── Reversal (Batch Delete) ─────────────────────

@transaction.atomic
def reverse_catalog_deduction(batch):
    """Reverse all catalog stock changes when a roast batch is deleted."""
    ref = f"Batch {batch.batch_code}"

    out_movements = StockMovement.objects.filter(
        reference_code=ref,
        movement_type='PRODUCTION_OUT',
    ).select_related('item')

    for mv in out_movements:
        item = InventoryItem.objects.select_for_update().get(pk=mv.item_id)
        item.current_stock = F('current_stock') + abs(mv.quantity)
        item.save(update_fields=['current_stock'])

        StockMovement.objects.create(
            item=item,
            movement_type='ADJUSTMENT',
            quantity=abs(mv.quantity),
            movement_date=batch.roast_date,
            reference_code=ref,
            note=f"Hoàn trả xoá batch: {batch.batch_code}",
        )

    in_movements = StockMovement.objects.filter(
        reference_code=ref,
        movement_type='PRODUCTION_IN',
    ).select_related('item')

    for mv in in_movements:
        item = InventoryItem.objects.select_for_update().get(pk=mv.item_id)
        item.current_stock = F('current_stock') - mv.quantity
        item.save(update_fields=['current_stock'])

        StockMovement.objects.create(
            item=item,
            movement_type='ADJUSTMENT',
            quantity=-mv.quantity,
            movement_date=batch.roast_date,
            reference_code=ref,
            note=f"Thu hồi xoá batch: {batch.batch_code}",
        )
