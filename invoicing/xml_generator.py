"""
SRI Ecuador Electronic Invoice XML Generator — Factura v1.1.0, unsigned output only.

Scope:
- Factura XML version 1.1.0 only.
- Unsigned output (no XAdES-BES, no ds:Signature, no PKCS#12).
- No SRI web service calls (SOAP, recepción, autorización).
- No other document types (notas de crédito/débito, retenciones, guías, liquidaciones).
- No passport/exterior identifier support (deferred to post-MVP).

Entry point: generate_sri_xml(invoice_id) -> str
"""
import xml.etree.ElementTree as ET
from collections import defaultdict
from decimal import Decimal
from xml.dom import minidom

from .models import EcuadorianInvoiceDetails, Invoice, InvoiceLine


# ---------------------------------------------------------------------------
# Lookup tables (SRI Ficha Técnica v2.32, Tabla 17 / Tabla 24)
# ---------------------------------------------------------------------------

# IVA code → (codigoPorcentaje, tarifa string)
# Tabla 17: 0=0%, 2=12%, 3=14%, 4=15%, 7=Exento
IVA_RATE_CODES = {
    0:  ("0",  "0"),
    12: ("2", "12"),
    14: ("3", "14"),
    15: ("4", "15"),
}

# Tabla 24: Payment method codes
PAYMENT_METHOD_CODES = {
    "cash":     "01",   # Sin utilización del sistema financiero
    "card":     "19",   # Tarjeta de crédito
    "transfer": "20",   # Otros con utilización del sistema financiero
}

# Tabla 6: Identifier type codes
IDENTIFIER_TYPE_CODES = {
    "ruc":    "04",
    "cedula": "05",
}

# Tabla 4: Environment codes
AMBIENTE_MAP = {"PRUEBAS": "1", "PRODUCCION": "2", "1": "1", "2": "2"}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _require_str(value, fallback=" "):
    """Return value if non-empty, else fallback. XSD minLength=1 fields."""
    s = str(value).strip() if value else ""
    return s if s else fallback


def _dec(value):
    """Convert any numeric value to Decimal safely."""
    return Decimal(str(value))


def _fmt2(value):
    """Format a Decimal or numeric to 2 decimal places string."""
    return str(_dec(value).quantize(Decimal("0.01")))


# ---------------------------------------------------------------------------
# Pre-generation validation
# ---------------------------------------------------------------------------

def _validate(invoice):
    """
    Raise ValueError for any condition that would produce invalid XML.
    Called at the top of generate_sri_xml before any XML building.
    """
    company = invoice.company

    if not company.name:
        raise ValueError("Company name is required for SRI XML generation.")
    if not company.ruc:
        raise ValueError("Company RUC is required for SRI XML generation.")

    try:
        sri_details = EcuadorianInvoiceDetails.objects.get(invoice=invoice)
    except EcuadorianInvoiceDetails.DoesNotExist:
        raise ValueError(
            f"EcuadorianInvoiceDetails not found for invoice {invoice.id}."
        )

    access_key = sri_details.access_key or ""
    if not (access_key.isdigit() and len(access_key) == 49):
        raise ValueError(
            f"access_key must be exactly 49 numeric digits; got: {repr(access_key)}"
        )

    if not invoice.invoiceline_set.exists():
        raise ValueError("Invoice has no lines; SRI XML cannot be generated.")

    is_consumidor_final = getattr(invoice, "is_consumidor_final", False)
    if not is_consumidor_final:
        if not invoice.client:
            raise ValueError(
                "Invoice has no client and is not marked as consumidor final."
            )
        if not invoice.client.identifier_number:
            raise ValueError(
                "Client identifier_number is required for SRI XML generation."
            )

    return sri_details


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def generate_sri_xml(invoice_id):
    """
    Generate an unsigned SRI-compliant XML string for a Factura v1.1.0.

    Args:
        invoice_id: Primary key of the Invoice to generate XML for.

    Returns:
        str: Pretty-printed XML string (UTF-8 decoded, with XML declaration).

    Raises:
        Invoice.DoesNotExist: If the invoice is not found.
        ValueError: If any required field is missing or invalid.
    """
    invoice = Invoice.objects.select_related("company", "client").get(id=invoice_id)

    # Validate before building XML — raises ValueError on any problem.
    sri_details = _validate(invoice)

    company = invoice.company
    access_key = sri_details.access_key
    is_consumidor_final = getattr(invoice, "is_consumidor_final", False)

    # Read EcuadorComplianceProfile for this company.
    # Falls back to safe defaults if no profile exists.
    try:
        from core.models import EcuadorComplianceProfile
        _profile = EcuadorComplianceProfile.objects.get(company=company)
    except EcuadorComplianceProfile.DoesNotExist:
        _profile = None

    # Ambiente: map string value to numeric code
    ambiente = AMBIENTE_MAP.get(str(sri_details.environment).upper(), "1")

    # Comprador identity
    if is_consumidor_final:
        tipo_id = "07"
        identificacion = "9999999999999"
        razon_social_comprador = "CONSUMIDOR FINAL"
    else:
        tipo_id = IDENTIFIER_TYPE_CODES.get(invoice.client.identifier_type, "04")
        identificacion = invoice.client.identifier_number
        razon_social_comprador = invoice.client.name

    # -----------------------------------------------------------------------
    # 1. Root element
    # -----------------------------------------------------------------------
    root = ET.Element("factura")
    root.set("id", "comprobante")
    root.set("version", "1.1.0")

    # -----------------------------------------------------------------------
    # 2. <infoTributaria> — element ORDER is enforced by XSD sequence
    #    ambiente, tipoEmision, razonSocial, nombreComercial(opt), ruc,
    #    claveAcceso, codDoc, estab, ptoEmi, secuencial, dirMatriz
    # -----------------------------------------------------------------------
    info_tributaria = ET.SubElement(root, "infoTributaria")
    ET.SubElement(info_tributaria, "ambiente").text = ambiente
    ET.SubElement(info_tributaria, "tipoEmision").text = "1"   # 1=normal offline
    ET.SubElement(info_tributaria, "razonSocial").text = (
        _profile.razon_social_sri if _profile and _profile.razon_social_sri else company.name
    )
    ET.SubElement(info_tributaria, "nombreComercial").text = (
        (_profile.nombre_comercial if _profile and _profile.nombre_comercial else None)
        or (_profile.razon_social_sri if _profile and _profile.razon_social_sri else None)
        or company.name
    )
    ET.SubElement(info_tributaria, "ruc").text = company.ruc
    ET.SubElement(info_tributaria, "claveAcceso").text = access_key
    ET.SubElement(info_tributaria, "codDoc").text = "01"   # 01 = Factura
    ET.SubElement(info_tributaria, "estab").text = sri_details.establishment
    ET.SubElement(info_tributaria, "ptoEmi").text = sri_details.emission_point
    ET.SubElement(info_tributaria, "secuencial").text = str(invoice.sequential).zfill(9)
    ET.SubElement(info_tributaria, "dirMatriz").text = _require_str(
        (_profile.direccion_matriz_sri if _profile and _profile.direccion_matriz_sri else None)
        or company.address or ''
    )

    # -----------------------------------------------------------------------
    # 3. <infoFactura> — element ORDER is enforced by XSD sequence
    #    fechaEmision, dirEstablecimiento(opt), contribuyenteEspecial(opt),
    #    obligadoContabilidad(opt), ...,
    #    tipoIdentificacionComprador, ..., razonSocialComprador,
    #    identificacionComprador, ...,
    #    totalSinImpuestos, totalDescuento, totalConImpuestos(block),
    #    propina, importeTotal, moneda, pagos
    # -----------------------------------------------------------------------
    info_factura = ET.SubElement(root, "infoFactura")
    ET.SubElement(info_factura, "fechaEmision").text = invoice.date.strftime("%d/%m/%Y")
    ET.SubElement(info_factura, "dirEstablecimiento").text = _require_str(company.address)
    _ce = (_profile.contribuyente_especial.strip() if _profile and _profile.contribuyente_especial else '')
    if _ce:
        ET.SubElement(info_factura, "contribuyenteEspecial").text = _ce
    ET.SubElement(info_factura, "obligadoContabilidad").text = (
        _profile.obligado_contabilidad if _profile else 'SI'
    )
    # RIMPE and agente_retencion XML elements deferred — require SRI compliance review
    # of element positioning and interaction with rate tables before implementing.
    ET.SubElement(info_factura, "tipoIdentificacionComprador").text = tipo_id
    ET.SubElement(info_factura, "razonSocialComprador").text = razon_social_comprador
    ET.SubElement(info_factura, "identificacionComprador").text = identificacion

    # Totals — use Decimal arithmetic
    total_sin_impuestos = (
        _dec(invoice.subtotal) - _dec(invoice.discount_amount)
    ).quantize(Decimal("0.01"))
    ET.SubElement(info_factura, "totalSinImpuestos").text = _fmt2(total_sin_impuestos)
    ET.SubElement(info_factura, "totalDescuento").text = _fmt2(invoice.discount_amount)

    # -----------------------------------------------------------------------
    # 3a. <totalConImpuestos> — proper child element tree, not a text node
    # -----------------------------------------------------------------------
    total_con_impuestos = ET.SubElement(info_factura, "totalConImpuestos")

    # Group invoice lines by tax key
    tax_groups = defaultdict(lambda: {"base": Decimal("0.00"), "valor": Decimal("0.00")})
    for line in invoice.invoiceline_set.all():
        rate = int(round(float(line.tax_rate_applied or 0)))
        if line.tax_type == "exempt":
            key = "exempt"
        else:
            key = rate
        tax_groups[key]["base"] += _dec(line.subtotal)
        if line.tax_type == "standard":
            iva = (
                _dec(line.subtotal) * _dec(line.tax_rate_applied) / Decimal("100")
            ).quantize(Decimal("0.01"))
            tax_groups[key]["valor"] += iva

    for key, amounts in tax_groups.items():
        ti = ET.SubElement(total_con_impuestos, "totalImpuesto")
        ET.SubElement(ti, "codigo").text = "2"  # 2 = IVA
        if key == "exempt":
            codigo_porcentaje = "7"
            tarifa_str = "0"
        else:
            codigo_porcentaje, tarifa_str = IVA_RATE_CODES.get(key, ("4", "15"))
        ET.SubElement(ti, "codigoPorcentaje").text = codigo_porcentaje
        ET.SubElement(ti, "baseImponible").text = _fmt2(amounts["base"])
        ET.SubElement(ti, "valor").text = _fmt2(amounts["valor"])

    # Propina, importeTotal, moneda — after totalConImpuestos per XSD sequence
    ET.SubElement(info_factura, "propina").text = "0.00"
    ET.SubElement(info_factura, "importeTotal").text = _fmt2(invoice.total_amount)
    ET.SubElement(info_factura, "moneda").text = "DOLAR"

    # -----------------------------------------------------------------------
    # 3b. <pagos><pago> — replaces bare <formaPago> in infoFactura
    # -----------------------------------------------------------------------
    forma_pago_code = PAYMENT_METHOD_CODES.get(invoice.payment_method or "transfer", "20")
    pagos = ET.SubElement(info_factura, "pagos")
    pago = ET.SubElement(pagos, "pago")
    ET.SubElement(pago, "formaPago").text = forma_pago_code
    ET.SubElement(pago, "total").text = _fmt2(invoice.total_amount)

    # -----------------------------------------------------------------------
    # 4. <detalles>
    # -----------------------------------------------------------------------
    detalles = ET.SubElement(root, "detalles")
    for line in invoice.invoiceline_set.all():
        detalle = ET.SubElement(detalles, "detalle")

        # codigoPrincipal: sku if set, else first 25 chars of product name
        if line.product.sku:
            codigo_principal = line.product.sku
        else:
            codigo_principal = line.product.name[:25]
        ET.SubElement(detalle, "codigoPrincipal").text = codigo_principal

        ET.SubElement(detalle, "descripcion").text = line.product.name
        ET.SubElement(detalle, "cantidad").text = str(line.quantity)
        ET.SubElement(detalle, "precioUnitario").text = _fmt2(line.unit_price)
        ET.SubElement(detalle, "descuento").text = _fmt2(line.discount_amount or Decimal("0.00"))
        ET.SubElement(detalle, "precioTotalSinImpuesto").text = _fmt2(line.subtotal)

        # <impuestos><impuesto> — XSD order: codigo, codigoPorcentaje, tarifa, baseImponible, valor
        impuestos = ET.SubElement(detalle, "impuestos")
        impuesto = ET.SubElement(impuestos, "impuesto")
        ET.SubElement(impuesto, "codigo").text = "2"  # 2 = IVA

        rate = int(round(float(line.tax_rate_applied or 0)))
        if line.tax_type == "standard":
            codigo_porcentaje, tarifa_str = IVA_RATE_CODES.get(rate, ("4", "15"))
            iva_valor = (
                _dec(line.subtotal) * _dec(line.tax_rate_applied) / Decimal("100")
            ).quantize(Decimal("0.01"))
        elif line.tax_type == "zero_rated":
            codigo_porcentaje, tarifa_str = "0", "0"
            iva_valor = Decimal("0.00")
        else:  # exempt
            codigo_porcentaje, tarifa_str = "7", "0"
            iva_valor = Decimal("0.00")

        ET.SubElement(impuesto, "codigoPorcentaje").text = codigo_porcentaje
        ET.SubElement(impuesto, "tarifa").text = tarifa_str
        ET.SubElement(impuesto, "baseImponible").text = _fmt2(line.subtotal)
        ET.SubElement(impuesto, "valor").text = str(iva_valor)

    # -----------------------------------------------------------------------
    # 5. <infoAdicional> — optional extra fields (client address, email)
    # -----------------------------------------------------------------------
    if not is_consumidor_final and invoice.client:
        info_adicional = ET.SubElement(root, "infoAdicional")
        campo_dir = ET.SubElement(info_adicional, "campoAdicional", nombre="Dirección")
        campo_dir.text = invoice.client.address if invoice.client.address else " "
        campo_email = ET.SubElement(info_adicional, "campoAdicional", nombre="Email")
        campo_email.text = invoice.client.email if invoice.client.email else " "

    # -----------------------------------------------------------------------
    # 6. Format and return
    # -----------------------------------------------------------------------
    rough_string = ET.tostring(root, "utf-8")
    reparsed_xml = minidom.parseString(rough_string)
    return reparsed_xml.toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")
