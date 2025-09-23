import xml.etree.ElementTree as ET
from xml.dom import minidom
from decimal import Decimal
from django.conf import settings
from .models import Invoice, InvoiceLine, EcuadorianInvoiceDetails

def generate_sri_xml(invoice_id):
    """
    Generates a valid XML string for an Ecuadorian electronic invoice.
    """
    try:
        invoice = Invoice.objects.get(id=invoice_id)
        sri_details = EcuadorianInvoiceDetails.objects.get(invoice=invoice)

        # 1. Create the root element <factura>
        root = ET.Element('factura')
        root.set('id', 'comprobante')
        root.set('version', '1.1.0')

        # 2. Add the <infoTributaria> block
        info_tributaria = ET.SubElement(root, 'infoTributaria')
        ET.SubElement(info_tributaria, 'ambiente').text = sri_details.environment
        ET.SubElement(info_tributaria, 'tipoEmision').text = sri_details.emission_type
        # Add your company's RUC, business name, and address from settings or a company profile model
        ET.SubElement(info_tributaria, 'razonSocial').text = "Your Business Name"
        ET.SubElement(info_tributaria, 'ruc').text = "Your RUC"
        ET.SubElement(info_tributaria, 'claveAcceso').text = sri_details.access_key
        ET.SubElement(info_tributaria, 'codDoc').text = "01" # Code for 'Factura'
        ET.SubElement(info_tributaria, 'estab').text = sri_details.establishment
        ET.SubElement(info_tributaria, 'ptoEmi').text = sri_details.emission_point
        ET.SubElement(info_tributaria, 'secuencial').text = sri_details.invoice.invoice_number.split('-')[-1].zfill(9)
        ET.SubElement(info_tributaria, 'dirMatriz').text = "Your Business Address"

        # 3. Add the <infoFactura> block
        info_factura = ET.SubElement(root, 'infoFactura')
        ET.SubElement(info_factura, 'fechaEmision').text = invoice.date.strftime('%d/%m/%Y')
        ET.SubElement(info_factura, 'dirEstablecimiento').text = "Your Establishment Address"
        ET.SubElement(info_factura, 'obligadoContabilidad').text = 'SI'
        ET.SubElement(info_factura, 'tipoIdentificacionComprador').text = '04' # 04: RUC
        ET.SubElement(info_factura, 'razonSocialComprador').text = invoice.client.name
        ET.SubElement(info_factura, 'identificacionComprador').text = invoice.client.ruc
        ET.SubElement(info_factura, 'totalSinImpuestos').text = str(round(invoice.total_amount, 2))
        ET.SubElement(info_factura, 'totalDescuento').text = '0.00'
        ET.SubElement(info_factura, 'propina').text = '0.00'
        ET.SubElement(info_factura, 'importeTotal').text = str(round(invoice.total_amount, 2))
        ET.SubElement(info_factura, 'moneda').text = 'DOLAR'
        ET.SubElement(info_factura, 'formaPago').text = '20' # 20: Otros con sistema financiero
        ET.SubElement(info_factura, 'totalConImpuestos').text = '0.00' # This block needs to be built with real tax data

        # 4. Add the <detalles> block
        detalles = ET.SubElement(root, 'detalles')
        for line in invoice.invoiceline_set.all():
            detalle = ET.SubElement(detalles, 'detalle')
            ET.SubElement(detalle, 'codigoPrincipal').text = line.product.sku
            ET.SubElement(detalle, 'descripcion').text = line.product.name
            ET.SubElement(detalle, 'cantidad').text = str(round(Decimal(line.quantity), 2))
            ET.SubElement(detalle, 'precioUnitario').text = str(round(line.price_per_unit, 2))
            ET.SubElement(detalle, 'precioTotalSinImpuesto').text = str(round(line.line_total, 2))

            # <impuestos> (Taxes for each line)
            impuestos_detalle = ET.SubElement(detalle, 'impuestos')
            impuesto = ET.SubElement(impuestos_detalle, 'impuesto')
            ET.SubElement(impuesto, 'codigo').text = '2' # 2: IVA
            ET.SubElement(impuesto, 'codigoPorcentaje').text = '0' # 0: 0% IVA
            ET.SubElement(impuesto, 'tarifa').text = '0'
            ET.SubElement(impuesto, 'baseImponible').text = str(round(line.line_total, 2))
            ET.SubElement(impuesto, 'valor').text = '0.00'

        # <infoAdicional> (Optional but very useful)
        info_adicional = ET.SubElement(root, 'infoAdicional')
        campo_adicional = ET.SubElement(info_adicional, 'campoAdicional', nombre="Dirección")
        campo_adicional.text = invoice.client.address if invoice.client.address else ''
        campo_adicional_email = ET.SubElement(info_adicional, 'campoAdicional', nombre="Email")
        campo_adicional_email.text = invoice.client.email if invoice.client.email else ''

        # 5. Format the XML for readability
        rough_string = ET.tostring(root, 'utf-8')
        reparsed_xml = minidom.parseString(rough_string)
        return reparsed_xml.toprettyxml(indent="  ", encoding="utf-8").decode('utf-8')

    except Exception as e:
        print(f"Error generating XML: {e}")
        return None