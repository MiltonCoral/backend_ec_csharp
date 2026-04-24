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
