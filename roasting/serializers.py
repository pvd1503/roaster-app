from rest_framework import serializers
from .models import (
    GreenBeanLot, Machine, RoastBatch, ProductionCost,
    InventoryLedger, BatchGreenBeanUsage
)


class GreenBeanLotSerializer(serializers.ModelSerializer):
    class Meta:
        model = GreenBeanLot
        fields = '__all__'
        read_only_fields = ['id', 'created_at']


class MachineSerializer(serializers.ModelSerializer):
    class Meta:
        model = Machine
        fields = '__all__'
        read_only_fields = ['id', 'created_at']


class BatchGreenBeanUsageSerializer(serializers.ModelSerializer):
    lot_code = serializers.CharField(source='green_bean_lot.lot_code', read_only=True)
    origin = serializers.CharField(source='green_bean_lot.origin', read_only=True)
    cost = serializers.SerializerMethodField()
    
    class Meta:
        model = BatchGreenBeanUsage
        fields = ['id', 'lot_code', 'origin', 'quantity_used_kg', 'price_per_kg', 'cost']
    
    def get_cost(self, obj):
        return float(obj.quantity_used_kg * obj.price_per_kg)


class RoastBatchSerializer(serializers.ModelSerializer):
    roaster_name = serializers.SerializerMethodField()
    machine_name = serializers.CharField(source='machine.name', read_only=True)
    bean_usages = BatchGreenBeanUsageSerializer(many=True, read_only=True)
    
    class Meta:
        model = RoastBatch
        fields = '__all__'
        read_only_fields = ['id', 'batch_code', 'loss_percent', 'qr_code_path', 'created_at']
    
    def get_roaster_name(self, obj):
        return obj.roaster.get_full_name() or obj.roaster.username


class RoastBatchCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating batches — triggers FIFO deduction."""
    
    class Meta:
        model = RoastBatch
        fields = [
            'roast_date', 'machine', 'roaster', 'green_bean_used_kg',
            'roasted_output_kg', 'qc_score', 'qc_note', 'profile_name',
            'temperature_start', 'temperature_end', 'roast_duration',
        ]


class ProductionCostSerializer(serializers.ModelSerializer):
    total = serializers.SerializerMethodField()
    batch_code = serializers.CharField(source='related_batch.batch_code', read_only=True)
    
    class Meta:
        model = ProductionCost
        fields = '__all__'
        read_only_fields = ['id', 'created_at']
    
    def get_total(self, obj):
        return float(obj.total)


class InventoryLedgerSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryLedger
        fields = '__all__'
        read_only_fields = ['id', 'created_at']
