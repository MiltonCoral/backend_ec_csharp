from decimal import Decimal

from django.template.loader import render_to_string


def render_invoice_pdf(invoice):
    invoice_lines = list(invoice.invoiceline_set.select_related('product').all())
    has_discount = any(line.discount_amount > 0 for line in invoice_lines)

    if invoice.subtotal and invoice.subtotal > 0:
        taxable_base = invoice.subtotal_standard - (
            invoice.discount_amount * invoice.subtotal_standard / invoice.subtotal
        )
    else:
        taxable_base = Decimal('0.00')

    status_label = {
        'draft': 'Borrador',
        'issued': 'Emitida',
        'paid': 'Pagada',
        'cancelled': 'Anulada',
    }.get(invoice.status, invoice.status)

    tax_rate = invoice.company.tax_rate

    enriched_lines = []
    for line in invoice_lines:
        enriched_lines.append({
            'sku': line.product.sku if hasattr(line.product, 'sku') else '',
            'product_name': line.product.name,
            'quantity': line.quantity,
            'unit_price': line.unit_price,
            'discount_amount': line.discount_amount,
            'subtotal': line.subtotal,
            'tax_label': f'IVA {tax_rate}%' if line.tax_type == 'standard' else
                         'IVA 0%' if line.tax_type == 'zero_rated' else 'Exento',
        })

    context = {
        'invoice': invoice,
        'company': invoice.company,
        'client': invoice.client,
        'lines': enriched_lines,
        'has_discount': has_discount,
        'taxable_base': round(float(taxable_base), 2),
        'status_label': status_label,
    }

    html = render_to_string('documents/invoice.html', context)

    try:
        import weasyprint
        return weasyprint.HTML(string=html).write_pdf()
    except OSError as e:
        logger.error(f'WeasyPrint OSError: {e}')
        raise
    except Exception as e:
        logger.error(f'PDF rendering error: {e}')
        raise
