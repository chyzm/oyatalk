from django.test import TestCase
from unittest.mock import patch, MagicMock
from patients.models import Patient
from whatsapp_bot.models import Conversation


class StateMachineGreetingTest(TestCase):
    def setUp(self):
        self.patient = Patient.objects.create(
            alias=Patient.generate_alias(),
            registration_source="whatsapp",
        )
        self.conv = Conversation.objects.create(
            patient=self.patient, state="greeting"
        )

    @patch("whatsapp_bot.state_machine.wa_client")
    def test_greeting_prompts_name_when_no_display_name(self, mock_wa):
        from whatsapp_bot.state_machine import StateMachine
        self.patient.display_name = ""
        self.patient.save()
        machine = StateMachine(self.conv, self.patient)
        machine.handle({"type": "text", "text": {"body": "hi"}})
        mock_wa.send_text.assert_called_once()
        self.conv.refresh_from_db()
        self.assertEqual(self.conv.state, "collecting_name")

    @patch("whatsapp_bot.state_machine.wa_client")
    def test_collecting_name_transitions_to_email(self, mock_wa):
        from whatsapp_bot.state_machine import StateMachine
        self.conv.state = "collecting_name"
        self.conv.save()
        machine = StateMachine(self.conv, self.patient)
        machine.handle({"type": "text", "text": {"body": "John Doe"}})
        self.conv.refresh_from_db()
        self.assertEqual(self.conv.state, "collecting_email")
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.display_name, "John Doe")
