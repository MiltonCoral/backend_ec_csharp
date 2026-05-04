from decimal import Decimal

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from clients.models import Client
from core.models import Company
from invoicing.models import Invoice, InvoiceLine
from suppliers.models import Supplier
from users.models import CustomUser

from .models import Product, Warehouse


def make_company(ruc, name='Test Co'):
    return Company.objects.create(ruc=ruc, name=name, tax_rate=Decimal('15.00'))


def make_user(company, username):
    user = CustomUser.objects.create_user(
        username=username, email=f'{username}@test.local', password='pass'
    )
    user.company = company
    user.save()
    return user


def auth_client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


class ProductListTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'u1')
        self.u2 = make_user(self.co2, 'u2')
        self.c1 = auth_client(self.u1)
        self.product = Product.objects.create(
            company=self.co1, name='Widget', cost=Decimal('10.00'), price=Decimal('15.00'),
        )

    def test_list_happy_path(self):
        res = self.c1.get('/api/products/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [p['id'] for p in res.data['results']]
        self.assertIn(self.product.id, ids)

    def test_list_unauthenticated_returns_401(self):
        res = APIClient().get('/api/products/')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_retrieve_cross_company_returns_404(self):
        res = auth_client(self.u2).get(f'/api/products/{self.product.id}/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_create_missing_cost_returns_400(self):
        res = self.c1.post('/api/products/', {'name': 'Bad'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('cost', res.data)


class ProductCreateTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001')
        self.u1 = make_user(self.co1, 'u1')
        self.c1 = auth_client(self.u1)

    def test_create_product_happy_path(self):
        res = self.c1.post('/api/products/', {
            'name': 'Hammer', 'cost': '8.00', 'price': '12.00',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['name'], 'Hammer')
        self.assertEqual(res.data['company'] if 'company' in res.data else self.co1.id, self.co1.id)
        p = Product.objects.get(id=res.data['id'])
        self.assertEqual(p.company, self.co1)

    def test_create_unauthenticated_returns_401(self):
        res = APIClient().post('/api/products/', {'name': 'X', 'cost': '1.00'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_create_company_isolation(self):
        co2 = make_company('1800000000000', 'Co2')
        u2 = make_user(co2, 'u2')
        auth_client(u2).post('/api/products/', {'name': 'Other', 'cost': '5.00', 'price': '8.00'}, format='json')
        self.assertFalse(Product.objects.filter(company=self.co1, name='Other').exists())

    def test_create_empty_name_returns_400(self):
        res = self.c1.post('/api/products/', {'name': '', 'cost': '5.00'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_delete_product_with_invoice_line_returns_400(self):
        product = Product.objects.create(
            company=self.co1, name='Linked', cost=Decimal('5.00'), price=Decimal('8.00'),
        )
        client_obj = Client.objects.create(
            company=self.co1, name='Buyer',
            identifier_type='ruc', identifier_number='1700000000010',
        )
        invoice = Invoice.objects.create(company=self.co1, client=client_obj, date='2026-01-01')
        InvoiceLine.objects.create(invoice=invoice, product=product, quantity=1)

        res = self.c1.delete(f'/api/products/{product.id}/')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('cannot be deleted', str(res.data))


# ── Product import tests ──────────────────────────────────────────────────────

import io

def _make_admin(company, email='importadmin@test.local'):
    u = CustomUser.objects.create_user(
        username=email, email=email, password='pass', role='admin',
    )
    u.company = company
    u.save()
    return u


def _make_csv(rows, headers=None):
    if headers is None:
        headers = ['nombre', 'sku', 'tipo', 'impuesto', 'costo', 'precio_venta', 'stock_inicial']
    buf = io.StringIO()
    import csv as _csv
    w = _csv.writer(buf)
    w.writerow(headers)
    for row in rows:
        w.writerow(row)
    return buf.getvalue().encode('utf-8')


class ProductImportTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(
            ruc='1790085783001', name='ImportCo', tax_rate=Decimal('15.00'),
        )
        self.admin = _make_admin(self.company)
        self.c = APIClient()
        self.c.force_authenticate(self.admin)

    def _post_csv(self, csv_bytes, confirm=False, content_type='text/csv'):
        from django.core.files.uploadedfile import SimpleUploadedFile
        url = '/api/products/import/' + ('?confirm=true' if confirm else '')
        f = SimpleUploadedFile('products.csv', csv_bytes, content_type=content_type)
        return self.c.post(url, {'file': f}, format='multipart')

    def test_import_preview_valid_csv(self):
        csv_data = _make_csv([
            ['Producto A', 'SKU-A', 'producto', '15', '5.00', '10.00', '50'],
            ['Producto B', 'SKU-B', 'servicio', '0',  '0.00', '20.00', '0'],
            ['Producto C', 'SKU-C', 'producto', '15', '3.00', '8.00',  '10'],
        ])
        res = self._post_csv(csv_data)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['valid_rows'], 3)
        self.assertEqual(res.data['error_rows'], [])
        self.assertEqual(len(res.data['preview']), 3)
        # No products created
        self.assertEqual(Product.objects.filter(company=self.company).count(), 0)

    def test_import_preview_mixed_errors(self):
        csv_data = _make_csv([
            ['Producto OK',  'SKU-OK',  'producto', '15', '5.00', '10.00', '5'],
            ['Sin Precio',   'SKU-BAD', 'producto', '15', '5.00', '',      '5'],
        ])
        res = self._post_csv(csv_data)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['valid_rows'], 1)
        self.assertEqual(len(res.data['error_rows']), 1)
        self.assertEqual(res.data['error_rows'][0]['row'], 3)
        self.assertIn('precio_venta', res.data['error_rows'][0]['error'])

    def test_import_confirm_creates_products(self):
        csv_data = _make_csv([
            ['Zapato', 'ZAP-001', 'producto', '15', '20.00', '40.00', '30'],
            ['Camisa', 'CAM-001', 'producto', '15', '10.00', '25.00', '20'],
        ])
        res = self._post_csv(csv_data, confirm=True)
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data['imported'], 2)
        self.assertEqual(Product.objects.filter(company=self.company).count(), 2)

    def test_import_rejects_oversized_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        big = SimpleUploadedFile(
            'big.csv', b'x' * (5 * 1024 * 1024 + 1), content_type='text/csv',
        )
        res = self.c.post('/api/products/import/', {'file': big}, format='multipart')
        self.assertEqual(res.status_code, 400)
        self.assertIn('5MB', str(res.data))

    def test_import_formula_injection_sanitized(self):
        csv_data = _make_csv([
            ['=SUM(1+1)', 'INJ-001', 'producto', '15', '5.00', '10.00', '5'],
        ])
        res = self._post_csv(csv_data, confirm=True)
        self.assertEqual(res.status_code, 201)
        product = Product.objects.get(company=self.company, sku='INJ-001')
        self.assertTrue(product.name.startswith("'"))
        self.assertFalse(product.name.startswith('='))

    def test_import_template_download(self):
        res = self.c.get('/api/products/import/template/')
        self.assertEqual(res.status_code, 200)
        self.assertIn('text/csv', res['Content-Type'])
        content = res.content.decode('utf-8')
        self.assertIn('nombre', content)
        self.assertIn('precio_venta', content)
        self.assertIn('sku', content)


# ── Supplier integration tests ─────────────────────────────────────────────────

def _make_supplier_admin(company, username):
    user = CustomUser.objects.create_user(
        username=username, email=f'{username}@test.local', password='pass',
        role='admin',
    )
    user.company = company
    user.save()
    return user


def _make_product(company, name, supplier=None):
    return Product.objects.create(
        company=company, name=name, sku=name,
        cost=Decimal('10.00'), price=Decimal('20.00'),
        tax_type='standard', supplier=supplier,
    )


class SupplierProductTests(TestCase):
    def setUp(self):
        self.company = make_company('1790000001001', 'Alpha Corp')
        self.admin = _make_supplier_admin(self.company, 'alpha_admin')
        self.client_api = auth_client(self.admin)
        self.supplier = Supplier.objects.create(
            company=self.company, name='Proveedor Uno', ruc='0991234560001',
        )

    def test_product_with_supplier(self):
        product = _make_product(self.company, 'Widget', supplier=self.supplier)
        res = self.client_api.get(f'/api/products/{product.id}/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['supplier'], self.supplier.id)
        self.assertEqual(res.data['supplier_name'], 'Proveedor Uno')

    def test_product_supplier_filter(self):
        supplier_b = Supplier.objects.create(
            company=self.company, name='Proveedor Dos', ruc='0997654320001',
        )
        prod_a = _make_product(self.company, 'ProductA', supplier=self.supplier)
        _make_product(self.company, 'ProductB', supplier=supplier_b)

        res = self.client_api.get(f'/api/products/?supplier_id={self.supplier.id}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [p['id'] for p in res.data['results']]
        self.assertIn(prod_a.id, ids)
        self.assertEqual(len(ids), 1)

    def test_supplier_company_scoping(self):
        company_b = make_company('0990000002001', 'Beta Corp')
        user_b = _make_supplier_admin(company_b, 'beta_admin')
        supplier_b = Supplier.objects.create(company=company_b, name='Proveedor B')

        res = auth_client(user_b).get(f'/api/suppliers/{self.supplier.id}/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)


# ── Warehouse tests ───────────────────────────────────────────────────────────

class WarehouseTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'wh_u1')
        self.u2 = make_user(self.co2, 'wh_u2')
        self.c1 = auth_client(self.u1)
        self.c2 = auth_client(self.u2)

    def test_warehouse_list_scoped_to_company(self):
        w1 = Warehouse.objects.create(company=self.co1, name='Co1 Main', address='Addr1')
        w2 = Warehouse.objects.create(company=self.co2, name='Co2 Main', address='Addr2')

        res = self.c1.get('/api/warehouses/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [w['id'] for w in res.data['results']]
        self.assertIn(w1.id, ids)
        self.assertNotIn(w2.id, ids)

    def test_create_warehouse_assigns_company(self):
        res = self.c1.post('/api/warehouses/', {'name': 'Main', 'address': ''}, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        warehouse = Warehouse.objects.get(pk=res.data['id'])
        self.assertEqual(warehouse.company, self.co1)

    def test_create_warehouse_does_not_accept_company_in_body(self):
        res = self.c1.post(
            '/api/warehouses/',
            {'name': 'Alt', 'address': '', 'company': self.co2.pk},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        warehouse = Warehouse.objects.get(pk=res.data['id'])
        self.assertEqual(warehouse.company, self.co1)

    def test_retrieve_cross_company_warehouse_returns_404(self):
        w1 = Warehouse.objects.create(company=self.co1, name='W1', address='')
        res = self.c2.get(f'/api/warehouses/{w1.pk}/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_cannot_assign_product_to_other_company_warehouse(self):
        w2 = Warehouse.objects.create(company=self.co2, name='W2', address='')
        p1 = Product.objects.create(
            company=self.co1, name='Widget', cost=Decimal('5.00'), price=Decimal('10.00'),
        )
        res = self.c1.patch(f'/api/products/{p1.pk}/', {'warehouse': w2.pk}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_warehouse_name_unique_per_company_not_globally(self):
        res1 = self.c1.post('/api/warehouses/', {'name': 'Main', 'address': ''}, format='json')
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)

        res2 = self.c2.post('/api/warehouses/', {'name': 'Main', 'address': ''}, format='json')
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)

    def test_delete_warehouse_sets_product_warehouse_to_null(self):
        w1 = Warehouse.objects.create(company=self.co1, name='W1', address='')
        p1 = Product.objects.create(
            company=self.co1, name='Linked', cost=Decimal('5.00'), price=Decimal('10.00'),
            warehouse=w1,
        )
        w1.delete()
        p1.refresh_from_db()
        self.assertIsNone(p1.warehouse)
