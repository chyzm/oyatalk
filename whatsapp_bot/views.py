"""
Termii inbound webhook.
GET  /webhook/ — not needed (Termii doesn't do a verification handshake)
POST /webhook/ — Termii sends inbound messages here
"""
import json
import logging
from django.http import JsonResponse
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator

from patients.models import Patient, hash_number
from whatsapp_bot.models import Conversation, Message
from whatsapp_bot.state_machine import StateMachine

logger = logging.getLogger(__name__)


@method_decorator(csrf_exempt, name="dispatch")
class WhatsAppWebhookView(View):

    def get(self, request):
        # Termii doesn't require a verification handshake — just return 200
        return JsonResponse({"status": "ok"})

    def post(self, request):
        try:
            body = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON"}, status=400)

        self._process(body)
        return JsonResponse({"status": "ok"})

    def _process(self, body: dict):
        try:
            # Termii inbound payload structure:
            # {
            #   "sender": "2348012345678",
            #   "text":   "Hello",
            #   "type":   "text" | "location" | "image" ...,
            #   "media":  { "url": "..." },   (if type != text)
            #   "data":   { "latitude": ..., "longitude": ... }  (if location)
            # }
            from_number = body.get("sender", "")
            msg_type    = body.get("type", "text")
            text        = body.get("text", "")

            if not from_number:
                return

            number_hash = hash_number(from_number)
            patient = Patient.objects.filter(wa_number_hash=number_hash).first()

            if not patient:
                patient = Patient(
                    alias=Patient.generate_alias(),
                    registration_source="whatsapp",
                )
                patient.set_wa_number(from_number)
                patient.save()
                logger.info(f"New patient: {patient.alias}")

            # Get or create active conversation
            conversation = (
                Conversation.objects.filter(
                    patient=patient,
                    state__in=[
                        "greeting", "collecting_name", "collecting_email",
                        "collecting_location", "menu", "collecting_items",
                        "confirming_order", "collecting_symptoms",
                        "queued", "consulting", "idle",
                    ]
                )
                .order_by("-updated_at")
                .first()
            )

            if not conversation:
                conversation = Conversation.objects.create(
                    patient=patient, state="greeting"
                )

            # Normalise message into the same structure the state machine expects
            normalised = self._normalise(body)

            Message.objects.create(
                conversation=conversation,
                direction="inbound",
                msg_type=msg_type,
                content=text,
                payload=body,
            )

            machine = StateMachine(conversation, patient)
            machine.handle(normalised)

        except Exception as e:
            logger.exception(f"Webhook error: {e}")

    @staticmethod
    def _normalise(body: dict) -> dict:
        """
        Convert Termii's payload shape to the format
        the state machine already understands.
        """
        msg_type = body.get("type", "text")

        if msg_type == "location":
            loc_data = body.get("data", {})
            return {
                "type": "location",
                "location": {
                    "latitude":  loc_data.get("latitude"),
                    "longitude": loc_data.get("longitude"),
                },
            }

        # Everything else treated as text
        return {
            "type": "text",
            "text": {"body": body.get("text", "")},
        }