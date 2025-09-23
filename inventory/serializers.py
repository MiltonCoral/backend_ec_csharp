from rest_framework import serializers
from .models import Product, InventoryMovement

class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = '__all__'
        read_only_fields = ['price']

    def create(self, validated_data):
        product = super().create(validated_data)
        product.set_selling_price(markup_percentage=30)
        return product

    def update(self, instance, validated_data):
        updated_product = super().update(instance, validated_data)
        if 'cost' in validated_data:
            updated_product.set_selling_price(markup_percentage=30)
        return updated_product

class InventoryMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryMovement
        fields = '__all__'

    def create(self, validated_data):
        movement = super().create(validated_data)
        
        # Update product stock based on movement type
        product = movement.product
        if movement.movement_type == 'IN':
            product.current_stock += movement.quantity
        elif movement.movement_type == 'OUT':
            product.current_stock -= movement.quantity
        # Note: You might want to add logic for ADJ (adjustment) as well.

        product.save()
        
        return movement