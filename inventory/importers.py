import csv
import io
from decimal import Decimal, InvalidOperation


COLUMN_MAP = {
    'nombre':        'name',
    'sku':           'sku',
    'tipo':          'product_type',
    'impuesto':      'tax_type',
    'costo':         'cost',
    'precio_venta':  'price',
    'stock_inicial': 'stock_quantity',
    'proveedor_ruc': '_proveedor_ruc',  # reserved; no Supplier model yet
}

TIPO_MAP = {
    'producto': 'product',
    'servicio': 'service',
}

IMPUESTO_MAP = {
    '15':     'standard',
    '0':      'zero_rated',
    'exento': 'exempt',
}


def sanitize_cell(value):
    if isinstance(value, str) and value and value[0] in ('=', '+', '-', '@'):
        return "'" + value
    return value


def _normalize_headers(raw_headers):
    return {h.strip().lower(): idx for idx, h in enumerate(raw_headers)}


def _parse_csv(file_bytes):
    text = file_bytes.decode('utf-8-sig', errors='replace')
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return [], []
    headers = rows[0]
    return headers, rows[1:]


def _parse_xlsx(file_bytes):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        return [], []
    headers = [str(c) if c is not None else '' for c in rows[0]]
    data_rows = [[str(c) if c is not None else '' for c in r] for r in rows[1:]]
    return headers, data_rows


def _cell(row, col_idx, default=''):
    if col_idx is None or col_idx >= len(row):
        return default
    return sanitize_cell(str(row[col_idx]).strip()) if row[col_idx] is not None else default


def validate_and_parse_rows(headers, data_rows, company):
    """Return (valid_rows, error_rows) where valid_rows are dicts ready for Product creation."""
    col = _normalize_headers(headers)

    # Map column names (case-insensitive)
    idx = {}
    for spanish, field in COLUMN_MAP.items():
        idx[field] = col.get(spanish)

    valid_rows = []
    error_rows = []

    from inventory.models import Product

    for row_num, row in enumerate(data_rows, start=2):
        # Skip completely blank rows
        if all((str(c).strip() == '' if c is not None else True) for c in row):
            continue

        errors = []

        name = _cell(row, idx.get('name'))
        if not name:
            errors.append('nombre no puede estar vacío')

        sku = _cell(row, idx.get('sku'))
        if not sku:
            errors.append('sku no puede estar vacío')
        elif Product.objects.filter(company=company, sku=sku).exists():
            errors.append('SKU ya existe para esta empresa')

        price_raw = _cell(row, idx.get('price'))
        if not price_raw:
            errors.append('precio_venta no puede estar vacío')
            price = None
        else:
            try:
                price = Decimal(price_raw.replace(',', '.'))
            except InvalidOperation:
                errors.append(f'precio_venta inválido: "{price_raw}"')
                price = None

        tipo_raw = _cell(row, idx.get('product_type'), 'producto').lower()
        product_type = TIPO_MAP.get(tipo_raw, 'product')

        impuesto_raw = _cell(row, idx.get('tax_type'), '15').lower()
        tax_type = IMPUESTO_MAP.get(impuesto_raw, 'standard')

        cost_raw = _cell(row, idx.get('cost'), '0')
        try:
            cost = Decimal(cost_raw.replace(',', '.')) if cost_raw else Decimal('0.00')
        except InvalidOperation:
            cost = Decimal('0.00')

        stock_raw = _cell(row, idx.get('stock_quantity'), '0')
        try:
            stock = int(float(stock_raw)) if stock_raw else 0
        except (ValueError, TypeError):
            stock = 0
        if product_type == 'service':
            stock = 0

        if errors:
            error_rows.append({'row': row_num, 'error': '; '.join(errors)})
        else:
            valid_rows.append({
                'name': name,
                'sku': sku,
                'product_type': product_type,
                'tax_type': tax_type,
                'cost': cost,
                'price': price,
                'stock_quantity': stock,
            })

    return valid_rows, error_rows


CSV_TEMPLATE_HEADERS = [
    'nombre', 'sku', 'tipo', 'impuesto', 'costo', 'precio_venta', 'stock_inicial', 'proveedor_ruc',
]
CSV_TEMPLATE_EXAMPLE = [
    'Camiseta Básica', 'CAM-001', 'producto', '15', '8.50', '15.00', '100', '',
]
