from rest_framework import serializers

from core.validators.ecuador import validate_cedula, validate_ruc
from .models import Client


class ClientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Client
        fields = [
            'id', 'name', 'identifier_type', 'identifier_number',
            'address', 'phone', 'email', 'is_active', 'created_at',
        ]
        read_only_fields = ['created_at']

    def validate(self, attrs):
        identifier_type = attrs.get('identifier_type') or (
            self.instance.identifier_type if self.instance else None
        )
        identifier_number = attrs.get('identifier_number') or (
            self.instance.identifier_number if self.instance else None
        )

        if identifier_number and identifier_type:
            try:
                if identifier_type == 'ruc':
                    validate_ruc(identifier_number)
                elif identifier_type == 'cedula':
                    validate_cedula(identifier_number)
            except Exception as e:
                raise serializers.ValidationError({'identifier_number': str(e)})

        return attrs
