from django.core.exceptions import ValidationError


def _mod10(digits):
    """Luhn-style mod-10 with alternating weights 2,1,2,1,... Returns expected verifier (0–9)."""
    total = 0
    for i, d in enumerate(digits):
        product = d * (2 if i % 2 == 0 else 1)
        total += product if product < 10 else product - 9
    return (10 - (total % 10)) % 10


def validate_cedula(value):
    if not isinstance(value, str) or not value.isdigit() or len(value) != 10:
        raise ValidationError('Cédula must be exactly 10 digits.')
    digits = [int(d) for d in value]
    province = int(value[:2])
    if province < 1 or province > 24:
        raise ValidationError('Invalid cédula: province code out of range (01–24).')
    verifier = _mod10(digits[:9])
    if verifier != digits[9]:
        raise ValidationError('Invalid cédula: verifier digit does not match.')


def validate_ruc(value):
    # Tier 1 — Structural Validation (all RUC types)

    # Step 1: exactly 13 numeric digits
    if isinstance(value, str):
        value = value.strip()
    if not isinstance(value, str) or not value.isdigit() or len(value) != 13:
        raise ValidationError('RUC must be exactly 13 digits.')

    digits = [int(d) for d in value]

    # Step 2: province code 01–24
    province = int(value[:2])
    if province < 1 or province > 24:
        raise ValidationError('Invalid province code.')

    # Step 3: type digit must be 0–5, 6, or 9
    ruc_type = digits[2]
    if not (0 <= ruc_type <= 5 or ruc_type == 6 or ruc_type == 9):
        raise ValidationError('Invalid RUC type identifier.')

    # Step 4: last three digits must not be '000'
    if value[10:] == '000':
        raise ValidationError('Invalid RUC suffix.')

    # Step 5: type-specific suffix
    if 0 <= ruc_type <= 5:
        if value[10:] != '001':
            raise ValidationError('Natural person RUC must end in 001.')
    elif ruc_type == 6:
        if value[9:] != '0001':
            raise ValidationError('Public entity RUC must end in 0001.')
    elif ruc_type == 9:
        if value[10:] != '001':
            raise ValidationError('Private company RUC must end in 001.')

    # Tier 2 — Check Digit (natural person only; SRI has deprecated this for types 6 and 9)
    if 0 <= ruc_type <= 5:
        verifier = _mod10(digits[:9])
        if verifier != digits[9]:
            raise ValidationError('Invalid RUC (natural person checksum failed).')


def validate_ecuador_tax_id(value):
    """Validates an Ecuadorian cédula (10 digits) or RUC (13 digits)."""
    if not isinstance(value, str) or not value.isdigit():
        raise ValidationError('Identifier must contain only digits.')
    if len(value) == 10:
        validate_cedula(value)
    elif len(value) == 13:
        validate_ruc(value)
    else:
        raise ValidationError('Ecuadorian identifier must be 10 digits (cédula) or 13 digits (RUC).')
