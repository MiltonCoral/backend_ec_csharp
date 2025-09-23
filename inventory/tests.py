from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient
from .models import Product, InventoryMovement

class ProductTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.product_data = {'name': 'Sample Product', 'sku': 'SP-001', 'cost': 10.00}
        self.product = Product.objects.create(**self.product_data)

    def test_product_creation_via_api(self):
        """
        Ensure we can create a new product and the price is set automatically.
        """
        new_product_data = {'name': 'Test Item', 'sku': 'TI-001', 'cost': 5.00}
        response = self.client.post(reverse('product-list'), new_product_data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Product.objects.count(), 2)
        # Check if the price was set correctly (e.g., 30% markup)
        self.assertEqual(response.data['price'], '6.50')

    def test_get_product_list(self):
        """
        Ensure the product list API returns data.
        """
        response = self.client.get(reverse('product-list'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

class InventoryMovementTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.product = Product.objects.create(name='Test Product', sku='TP-001', cost=1.00)

    def test_stock_out_movement_updates_stock(self):
        """
        Ensure creating a stock OUT movement decreases product stock.
        """
        initial_stock = 50
        self.product.current_stock = initial_stock
        self.product.save()

        movement_data = {
            'product': self.product.id,
            'movement_type': 'OUT',
            'quantity': 10
        }
        
        self.client.post(reverse('inventorymovement-list'), movement_data, format='json')
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, initial_stock - 10)