from rest_framework import serializers

from .models import InventoryMovement, Product, Warehouse


class WarehouseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Warehouse
        fields = ["id", "name", "address"]
        # company is excluded — injected server-side via CompanyModelViewSet.perform_create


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

    def validate_warehouse(self, value):
        if value is not None:
            request = self.context.get("request")
            if request and hasattr(request.user, "company") and value.company != request.user.company:
                raise serializers.ValidationError("Invalid warehouse.")
        return value


class InventoryMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryMovement
        fields = ['id', 'product', 'invoice', 'movement_type', 'quantity_delta', 'note', 'created_at']
        read_only_fields = ['created_at']
