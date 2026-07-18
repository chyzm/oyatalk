from django.test import TestCase
from django.utils import timezone
from datetime import timedelta
from patients.models import Patient, OTPToken, hash_number


class PatientAliasTest(TestCase):
    def test_alias_format(self):
        alias = Patient.generate_alias()
        self.assertTrue(alias.startswith("P-"))
        self.assertEqual(len(alias), 6)

    def test_alias_is_unique(self):
        # Create patients via DB so the while-loop deduplication is exercised
        aliases = set()
        for _ in range(10):
            p = Patient.objects.create(
                alias=Patient.generate_alias(),
                registration_source="web",
            )
            aliases.add(p.alias)
        self.assertEqual(len(aliases), 10)


class PatientNumberHashTest(TestCase):
    def test_hash_is_deterministic(self):
        self.assertEqual(hash_number("+2348012345678"), hash_number("+2348012345678"))

    def test_different_numbers_differ(self):
        self.assertNotEqual(hash_number("+2348012345678"), hash_number("+2348099999999"))

    def test_normalises_spaces(self):
        self.assertEqual(hash_number("+234 801 234 5678"), hash_number("+2348012345678"))


class OTPTokenTest(TestCase):
    def setUp(self):
        self.patient = Patient.objects.create(
            alias=Patient.generate_alias(),
            registration_source="web",
        )

    def _make_otp(self, raw="123456", purpose="email_verify", minutes=10):
        return OTPToken.objects.create(
            patient=self.patient,
            token_hash=OTPToken.hash_token(raw),
            purpose=purpose,
            channel="email",
            expires_at=timezone.now() + timedelta(minutes=minutes),
        )

    def test_correct_code_matches(self):
        otp = self._make_otp("654321")
        self.assertEqual(otp.token_hash, OTPToken.hash_token("654321"))

    def test_wrong_code_does_not_match(self):
        otp = self._make_otp("654321")
        self.assertNotEqual(otp.token_hash, OTPToken.hash_token("000000"))

    def test_expired_otp_not_returned(self):
        self._make_otp(minutes=-1)
        active = OTPToken.objects.filter(
            patient=self.patient, used=False,
            expires_at__gt=timezone.now(),
        ).first()
        self.assertIsNone(active)

    def test_active_otp_returned(self):
        self._make_otp(minutes=10)
        active = OTPToken.objects.filter(
            patient=self.patient, used=False,
            expires_at__gt=timezone.now(),
        ).first()
        self.assertIsNotNone(active)
