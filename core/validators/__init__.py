from django.core.exceptions import ValidationError

from .ecuador import validate_cedula, validate_ecuador_tax_id, validate_ruc


def validate_tax_id(value, country='EC'):
    """Dispatch to country-specific tax ID validator."""
    if country == 'EC':
        return validate_ecuador_tax_id(value)
    raise ValidationError(f"No validator registered for country '{country}'.")
