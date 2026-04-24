from decimal import Decimal

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from core.models import Company
from users.models import CustomUser

from .models import Client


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


class ClientListTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'u1')
        self.u2 = make_user(self.co2, 'u2')
        self.c1 = auth_client(self.u1)
        self.client_obj = Client.objects.create(
            company=self.co1, name='Alice',
            identifier_type='ruc', identifier_number='1700000000010',
        )

    def test_list_happy_path(self):
        res = self.c1.get('/api/clients/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [c['id'] for c in res.data['results']]
        self.assertIn(self.client_obj.id, ids)

    def test_list_unauthenticated_returns_401(self):
        res = APIClient().get('/api/clients/')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_retrieve_cross_company_returns_404(self):
        res = auth_client(self.u2).get(f'/api/clients/{self.client_obj.id}/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_company_isolation_on_list(self):
        Client.objects.create(
            company=self.co2, name='Bob',
            identifier_type='ruc', identifier_number='1800000000010',
        )
        res = self.c1.get('/api/clients/')
        names = [c['name'] for c in res.data['results']]
        self.assertNotIn('Bob', names)


class ClientCreateTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001')
        self.u1 = make_user(self.co1, 'u1')
        self.c1 = auth_client(self.u1)

    def test_create_client_happy_path(self):
        res = self.c1.post('/api/clients/', {
            'name': 'Carlos',
            'identifier_type': 'cedula',
            'identifier_number': '1700000001',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['name'], 'Carlos')

    def test_create_unauthenticated_returns_401(self):
        res = APIClient().post('/api/clients/', {
            'name': 'X', 'identifier_type': 'cedula', 'identifier_number': '1700000001',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_create_invalid_cedula_returns_400(self):
        res = self.c1.post('/api/clients/', {
            'name': 'Bad',
            'identifier_type': 'cedula',
            'identifier_number': '1700000002',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('identifier_number', res.data)

    def test_create_invalid_ruc_returns_400(self):
        # '1700000000002': same as valid test RUC but verifier digit 2 ≠ computed 1
        res = self.c1.post('/api/clients/', {
            'name': 'Bad RUC',
            'identifier_type': 'ruc',
            'identifier_number': '1700000000002',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
