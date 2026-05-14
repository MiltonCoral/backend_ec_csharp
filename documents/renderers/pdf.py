import logging
from decimal import Decimal

from django.template.loader import render_to_string

try:
    import weasyprint
except OSError:
    # WeasyPrint can raise OSError at import time if system fonts are missing.
    # We re-raise at call time instead.
    weasyprint = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


def render_invoice_pdf(invoice):
    if weasyprint is None:
        raise RuntimeError("WeasyPrint unavailable — system dependencies missing.")
    # Re-fetch to ensure company and client are loaded without N+1 queries
    from invoicing.models import Invoice
    invoice = Invoice.objects.select_related('company', 'client').prefetch_related(
        'invoiceline_set__product'
    ).get(pk=invoice.pk)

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

    try:
        sri_details = invoice.ecuadorianinvoicedetails
    except Exception:
        sri_details = None
    context['sri_details'] = sri_details

    html = render_to_string('documents/invoice.html', context)

    try:
        return weasyprint.HTML(string=html).write_pdf()
    except OSError as e:
        logger.error(f'WeasyPrint OSError: {e}')
        raise
    except Exception as e:
        logger.error(f'PDF rendering error: {e}')
        raise
