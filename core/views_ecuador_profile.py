"""
EcuadorComplianceProfile API endpoint.

GET  /api/ecuador-profile/  — returns profile for the authenticated user's company
PUT  /api/ecuador-profile/  — creates or fully replaces the profile (admin/staff only)
PATCH /api/ecuador-profile/ — partial update of an existing profile (admin/staff only)

The company field is always inferred from request.user.company.
It is never accepted from the request body.
"""
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import EcuadorComplianceProfile
from core.permissions import IsAdminOrStaff


class EcuadorComplianceProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = EcuadorComplianceProfile
        fields = [
            'sri_environment', 'nombre_comercial', 'obligado_contabilidad',
            'contribuyente_especial', 'rimpe', 'agente_retencion',
            'default_establishment', 'default_emission_point',
            'razon_social_sri', 'direccion_matriz_sri',
            'ruc_lookup_completed_at', 'verification_status',
            'profile_confirmed_at', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'razon_social_sri', 'direccion_matriz_sri', 'ruc_lookup_completed_at',
            'verification_status', 'profile_confirmed_at', 'created_at', 'updated_at',
        ]

    def validate_contribuyente_especial(self, value):
        return value.strip()


class EcuadorComplianceProfileView(APIView):

    def get_permissions(self):
        if self.request.method in ('PUT', 'PATCH'):
            return [IsAdminOrStaff()]
        return [IsAuthenticated()]

    def _get_profile(self, company):
        try:
            return EcuadorComplianceProfile.objects.get(company=company)
        except EcuadorComplianceProfile.DoesNotExist:
            return None

    def get(self, request):
        profile = self._get_profile(request.user.company)
        if profile is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(EcuadorComplianceProfileSerializer(profile).data)

    def put(self, request):
        # Upsert: get existing or create a shell instance
        profile, _created = EcuadorComplianceProfile.objects.get_or_create(
            company=request.user.company,
            defaults={'verification_status': 'unverified'},
        )
        serializer = EcuadorComplianceProfileSerializer(
            profile, data=request.data, partial=False
        )
        serializer.is_valid(raise_exception=True)
        profile = serializer.save(
            verification_status='pending_review',
            profile_confirmed_at=timezone.now(),
        )
        from core.audit import log_action
        log_action(request.user, 'ecuador_profile.updated', profile)
        return Response(EcuadorComplianceProfileSerializer(profile).data)

    def patch(self, request):
        profile = self._get_profile(request.user.company)
        if profile is None:
            return Response(
                {'error': 'Profile does not exist. Use PUT to create.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = EcuadorComplianceProfileSerializer(
            profile, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        profile = serializer.save(
            verification_status='pending_review',
            profile_confirmed_at=timezone.now(),
        )
        from core.audit import log_action
        log_action(request.user, 'ecuador_profile.updated', profile)
        return Response(EcuadorComplianceProfileSerializer(profile).data)
