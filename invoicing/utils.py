import random as _random
from decimal import Decimal, ROUND_HALF_UP


_ZERO = Decimal('0.00')
_CENT = Decimal('0.01')


def _q(value):
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def calculate_line(product_price, quantity, line_discount_rate, company_tax_rate, tax_type):
    """Compute derived fields for a single invoice line.

    Returns a dict with unit_price, discount_amount, subtotal (net line total),
    tax_rate_applied, and tax_type.
    """
    unit_price = _q(Decimal(str(product_price)))
    qty = Decimal(str(quantity))
    discount_rate = _q(Decimal(str(line_discount_rate)))

    gross = _q(unit_price * qty)
    discount_amount = _q(gross * discount_rate / Decimal('100'))
    subtotal = gross - discount_amount

    if tax_type == 'standard':
        tax_rate_applied = _q(Decimal(str(company_tax_rate)))
    else:
        tax_rate_applied = _ZERO

    return {
        'unit_price': unit_price,
        'discount_rate': discount_rate,
        'discount_amount': discount_amount,
        'subtotal': subtotal,
        'tax_type': tax_type,
        'tax_rate_applied': tax_rate_applied,
    }


def calculate_invoice_totals(lines, invoice_discount_rate, company_tax_rate):
    """Compute all invoice-level totals from a list of InvoiceLine objects.

    lines: iterable of InvoiceLine (must have .subtotal and .tax_type)
    invoice_discount_rate: Decimal percentage (0–100)
    company_tax_rate: Decimal percentage (e.g. 15.00)

    Returns a dict with all calculated totals.
    """
    subtotal_standard = _ZERO
    subtotal_zero = _ZERO
    subtotal_exempt = _ZERO

    for line in lines:
        tax_type = line.tax_type if hasattr(line, 'tax_type') else line['tax_type']
        line_net = line.subtotal if hasattr(line, 'subtotal') else line['subtotal']
        if tax_type == 'standard':
            subtotal_standard += line_net
        elif tax_type == 'zero_rated':
            subtotal_zero += line_net
        else:
            subtotal_exempt += line_net

    subtotal = subtotal_standard + subtotal_zero + subtotal_exempt
    discount_rate = _q(Decimal(str(invoice_discount_rate)))

    if subtotal == _ZERO:
        return {
            'subtotal_standard': _ZERO,
            'subtotal_zero': _ZERO,
            'subtotal_exempt': _ZERO,
            'subtotal': _ZERO,
            'discount_amount': _ZERO,
            'tax_amount': _ZERO,
            'total_amount': _ZERO,
        }

    invoice_discount = _q(subtotal * discount_rate / Decimal('100'))
    taxable_base = _q(
        subtotal_standard - invoice_discount * subtotal_standard / subtotal
    )
    tax_amount = _q(taxable_base * Decimal(str(company_tax_rate)) / Decimal('100'))
    total_amount = subtotal - invoice_discount + tax_amount

    return {
        'subtotal_standard': subtotal_standard,
        'subtotal_zero': subtotal_zero,
        'subtotal_exempt': subtotal_exempt,
        'subtotal': subtotal,
        'discount_amount': invoice_discount,
        'tax_amount': tax_amount,
        'total_amount': total_amount,
    }


# ---------------------------------------------------------------------------
# SRI claveAcceso generation (Ficha Técnica v2.32, Section 5.2)
# ---------------------------------------------------------------------------

_AMBIENTE_CODE = {
    "PRUEBAS":    "1",
    "PRODUCCION": "2",
    "1": "1",
    "2": "2",
}

_TIPO_EMISION_NORMAL = "1"
_DOC_TYPE_FACTURA = "01"


def _modulo11(digits_48: str) -> str:
    """
    Compute the SRI modulo-11 check digit over a 48-digit prefix string.

    Algorithm (Ficha Técnica v2.32, Section 5.2):
    - Weight for digit at index i (0=leftmost, 47=rightmost): ((47 - i) % 6) + 2
      This gives: rightmost digit (i=47) weight=2, next (i=46) weight=3, ..., (i=42) weight=7,
      then cycles: (i=41) weight=2, etc.
    - total = sum(digit[i] * weight[i] for i in 0..47)
    - remainder = total % 11
    - result = 11 - remainder
    - Special cases: result==11 → '0'; result==10 → '1'; else str(result)
    """
    if len(digits_48) != 48 or not digits_48.isdigit():
        raise ValueError(
            f"_modulo11 requires exactly 48 numeric digits; got length={len(digits_48)}"
        )
    total = sum(int(d) * (((47 - i) % 6) + 2) for i, d in enumerate(digits_48))
    result = 11 - (total % 11)
    if result == 11:
        return "0"
    if result == 10:
        return "1"
    return str(result)


def generate_numeric_code() -> str:
    """Return a random 8-digit numeric string (codigoNumerico for claveAcceso)."""
    return str(_random.randint(10_000_000, 99_999_999))


def generate_access_key(invoice, sri_details) -> str:
    """
    Generate the 49-digit SRI claveAcceso for a factura.

    Structure (Ficha Técnica v2.32, Tabla 1):
      fechaEmision(8) + tipoComprobante(2) + ruc(13) + tipoAmbiente(1)
      + serie(6) + secuencial(9) + codigoNumerico(8) + tipoEmision(1)
      + digitoVerificador(1)

    Args:
        invoice: Invoice instance — must have .date, .sequential, and .company (with .ruc)
        sri_details: EcuadorianInvoiceDetails instance — must have .environment,
                     .establishment, .emission_point, .document_type, .numeric_code

    Returns:
        str: 49-digit access key string

    Raises:
        ValueError: if any required input is missing or the wrong length
    """
    company = invoice.company
    if not company.ruc or len(company.ruc) != 13 or not company.ruc.isdigit():
        raise ValueError(
            f"Company RUC must be exactly 13 numeric digits; got {company.ruc!r}"
        )

    # 1. fechaEmision: ddmmaaaa
    fecha = invoice.date.strftime("%d%m%Y")

    # 2. tipoComprobante: 2 digits — '01' for factura
    tipo_comprobante = (sri_details.document_type or _DOC_TYPE_FACTURA).zfill(2)

    # 3. RUC: 13 digits
    ruc = company.ruc

    # 4. tipoAmbiente: 1 digit
    ambiente = _AMBIENTE_CODE.get(str(sri_details.environment or "PRUEBAS").upper())
    if ambiente is None:
        raise ValueError(
            f"Unknown SRI environment value: {sri_details.environment!r}. "
            "Expected 'PRUEBAS' or 'PRODUCCION'."
        )

    # 5. Serie: establishment(3) + emission_point(3)
    estab = (sri_details.establishment or "001").zfill(3)
    pto_emi = (sri_details.emission_point or "001").zfill(3)
    serie = estab + pto_emi

    # 6. Secuencial: 9 digits, zero-padded
    secuencial = str(invoice.sequential).zfill(9)
    if len(secuencial) != 9:
        raise ValueError(
            f"Invoice sequential {invoice.sequential} exceeds 9 digits when padded."
        )

    # 7. codigoNumerico: 8 digits — use stored value if present, else generate
    if (sri_details.numeric_code
            and len(sri_details.numeric_code) == 8
            and sri_details.numeric_code.isdigit()):
        codigo_numerico = sri_details.numeric_code
    else:
        codigo_numerico = generate_numeric_code()
        sri_details.numeric_code = codigo_numerico

    # 8. tipoEmision: always '1' (normal, offline)
    tipo_emision = _TIPO_EMISION_NORMAL

    # Assemble 48-digit prefix
    prefix = (
        fecha + tipo_comprobante + ruc + ambiente + serie + secuencial
        + codigo_numerico + tipo_emision
    )

    if len(prefix) != 48:
        raise ValueError(
            f"Internal error: 48-digit prefix has length {len(prefix)}: {prefix!r}"
        )

    # 9. digitoVerificador: modulo-11 over the 48-digit prefix
    digito = _modulo11(prefix)

    return prefix + digito
