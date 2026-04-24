from rest_framework import serializers

from .models import InventoryMovement, Product


class ProductSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(
        source='supplier.name', read_only=True, allow_null=True,
    )

    class Meta:
        model = Product
        fields = [
            'id', 'name', 'product_type', 'sku', 'description',
            'tax_type', 'cost', 'price', 'stock_quantity', 'is_active',
            'created_at', 'warehouse', 'supplier', 'supplier_name',
        ]
        read_only_fields = ['created_at', 'supplier_name']


class InventoryMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryMovement
        fields = ['id', 'product', 'invoice', 'movement_type', 'quantity_delta', 'note', 'created_at']
        read_only_fields = ['created_at']
