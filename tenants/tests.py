from django.test import TestCase
from tenants.models import Tenant, PlatformUser


class PlatformUserPasswordTest(TestCase):
    def setUp(self):
        self.user = PlatformUser(
            role="superadmin", full_name="Test Admin", email="admin@test.ng"
        )
        self.user.set_password("securepass123")
        self.user.save()

    def test_correct_password_verified(self):
        self.assertTrue(self.user.check_password("securepass123"))

    def test_wrong_password_rejected(self):
        self.assertFalse(self.user.check_password("wrongpass"))


class TenantCreationTest(TestCase):
    def test_tenant_defaults(self):
        t = Tenant.objects.create(name="Test Pharmacy", type="pharmacy")
        self.assertEqual(t.kyc_status, "pending")
        self.assertFalse(t.is_active)

    def test_is_pharmacy_property(self):
        t = Tenant(type="pharmacy")
        self.assertTrue(t.is_pharmacy)
        self.assertFalse(t.is_doctor_practice)
