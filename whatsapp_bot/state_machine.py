"""
Conversation state machine.
Each state has a handler that receives the incoming message, acts on it,
replies, and transitions to the next state.
"""
from django.utils import timezone
from patients.models import Patient, OTPToken, AccountLinkRequest, hash_number
from tenants.models import Tenant
from whatsapp_bot.models import Conversation, Message
from whatsapp_bot.client import wa_client
from orders.models import MedicationOrder
from consults.models import ConsultSession
import logging

logger = logging.getLogger(__name__)


class StateMachine:
    def __init__(self, conversation: Conversation, patient: Patient):
        self.conv = conversation
        self.patient = patient
        self.to = patient.get_wa_number()

    def handle(self, message: dict):
        """
        Route an incoming WhatsApp message to the correct state handler.
        message = parsed payload from the webhook.
        """
        msg_type = message.get("type", "text")
        state = self.conv.state

        handler_map = {
            "greeting":           self._handle_greeting,
            "collecting_name":    self._handle_collecting_name,
            "collecting_email":   self._handle_collecting_email,
            "collecting_location":self._handle_collecting_location,
            "menu":               self._handle_menu,
            "collecting_items":   self._handle_collecting_items,
            "confirming_order":   self._handle_confirming_order,
            "collecting_symptoms":self._handle_collecting_symptoms,
            "consulting":         self._handle_consulting,
            "idle":               self._handle_idle,
        }

        handler = handler_map.get(state, self._handle_unknown)
        handler(message)

    # ------------------------------------------------------------------
    # Registration flow
    # ------------------------------------------------------------------

    def _handle_greeting(self, message: dict):
        name = self.patient.display_name
        if not name:
            wa_client.send_text(
                self.to,
                "👋 Welcome to OyaTalk!\n\nI'm your health assistant. "
                "Let's get you set up.\n\nWhat's your full name?"
            )
            self.conv.transition("collecting_name")
        else:
            self._show_menu()

    def _handle_collecting_name(self, message: dict):
        name = self._extract_text(message).strip()
        if len(name) < 2:
            wa_client.send_text(self.to, "Please enter your full name.")
            return
        self.patient.display_name = name
        self.patient.save(update_fields=["display_name", "updated_at"])
        wa_client.send_text(
            self.to,
            f"Nice to meet you, {name}! 🙂\n\n"
            "What's your email address? (Type *skip* if you'd prefer not to share)"
        )
        self.conv.transition("collecting_email")

    def _handle_collecting_email(self, message: dict):
        text = self._extract_text(message).strip().lower()
        if text != "skip":
            import re
            if not re.match(r"[^@]+@[^@]+\.[^@]+", text):
                wa_client.send_text(self.to, "That doesn't look like a valid email. Try again or type *skip*.")
                return
            self.patient.email = text
            self.patient.save(update_fields=["email", "updated_at"])

        # Check if this patient already has a web account with this email
        if self.patient.email:
            self._check_existing_web_account(self.patient.email)

        wa_client.send_location_request(
            self.to,
            "Great! Now please share your location so we can find the nearest pharmacy to you. "
            "Tap the button below, or simply type your city or area."
        )
        self.conv.transition("collecting_location")

    def _handle_collecting_location(self, message: dict):
        msg_type = message.get("type")

        if msg_type == "location":
            loc = message.get("location", {})
            self.patient.latitude = loc.get("latitude")
            self.patient.longitude = loc.get("longitude")
            self.patient.save(update_fields=["latitude", "longitude", "updated_at"])
        else:
            # Text fallback — geocode later via Celery task
            text = self._extract_text(message).strip()
            self.patient.location_text = text
            self.patient.save(update_fields=["location_text", "updated_at"])

        self._show_menu()

    def _check_existing_web_account(self, email: str):
        """
        If a web-registered patient shares the same email,
        prompt to link accounts.
        """
        from patients.models import PatientAuth
        try:
            existing_auth = PatientAuth.objects.select_related("patient").get(email=email)
            if existing_auth.patient != self.patient:
                wa_client.send_text(
                    self.to,
                    f"ℹ️ We found a OyaTalk web account with this email.\n\n"
                    "Would you like to link your WhatsApp to that account? "
                    "Reply *YES* to link or *NO* to keep them separate."
                )
                # Store pending link in conv context
                self.conv.context["pending_link_patient_id"] = str(existing_auth.patient.id)
                self.conv.save(update_fields=["context", "updated_at"])
        except PatientAuth.DoesNotExist:
            pass

    # ------------------------------------------------------------------
    # Main menu
    # ------------------------------------------------------------------

    def _show_menu(self):
        wa_client.send_buttons(
            self.to,
            f"Hi {self.patient.display_name} 👋\n\nHow can we help you today?",
            buttons=[
                {"id": "order_meds", "title": "🛒 Order medication"},
                {"id": "see_doctor",  "title": "🩺 See a doctor"},
                {"id": "my_orders",   "title": "📋 My orders"},
            ]
        )
        self.conv.transition("menu")

    def _handle_menu(self, message: dict):
        raw = self._extract_text(message).strip()
        if self._try_account_link_otp(raw):
            return
        reply_id = self._extract_button_id(message)
        text = raw.lower()

        choice = reply_id or text

        if "order" in choice:
            wa_client.send_text(
                self.to,
                "🛒 *Order Medication*\n\n"
                "Please list the medications you need.\n"
                "Example:\n  Paracetamol x2 strips\n  Amoxicillin 500mg x1\n\n"
                "Type your list and send when ready."
            )
            self.conv.transition("collecting_items")

        elif "doctor" in choice or "see" in choice:
            wa_client.send_text(
                self.to,
                "🩺 *Doctor Consultation*\n\n"
                "Please describe your symptoms or what you'd like to discuss with the doctor."
            )
            self.conv.transition("collecting_symptoms")

        elif "order" in choice and "my" in choice:
            self._show_recent_orders()

        else:
            wa_client.send_text(self.to, "Please choose an option from the menu.")
            self._show_menu()

    # ------------------------------------------------------------------
    # Order flow
    # ------------------------------------------------------------------

    def _handle_collecting_items(self, message: dict):
        items_text = self._extract_text(message).strip()
        if not items_text:
            wa_client.send_text(self.to, "Please list the medications you need.")
            return

        # Parse into structured list (simple line-by-line for MVP)
        items = [{"raw": line.strip()} for line in items_text.splitlines() if line.strip()]
        self.conv.context["pending_items"] = items
        self.conv.save(update_fields=["context", "updated_at"])

        # Find nearest pharmacy
        pharmacy = self._find_nearest_pharmacy()
        if not pharmacy:
            wa_client.send_text(
                self.to,
                "😔 Sorry, we couldn't find an approved pharmacy near your location. "
                "Please try again later or update your location."
            )
            self._show_menu()
            return

        self.conv.tenant = pharmacy
        self.conv.type = "order"
        self.conv.save(update_fields=["tenant", "type", "updated_at"])

        items_display = "\n".join(f"  • {i['raw']}" for i in items)
        wa_client.send_buttons(
            self.to,
            f"✅ *Order Summary*\n\n{items_display}\n\n"
            f"📍 Pharmacy: *{pharmacy.name}*\n"
            f"📍 Location: {pharmacy.city or pharmacy.address}\n\n"
            "Shall we place this order?",
            buttons=[
                {"id": "confirm_order", "title": "✅ Confirm order"},
                {"id": "cancel_order",  "title": "❌ Cancel"},
            ]
        )
        self.conv.transition("confirming_order")

    def _handle_confirming_order(self, message: dict):
        reply_id = self._extract_button_id(message)
        text = self._extract_text(message).lower()
        choice = reply_id or text

        if "confirm" in choice:
            items = self.conv.context.get("pending_items", [])
            order = MedicationOrder.objects.create(
                conversation=self.conv,
                patient=self.patient,
                tenant=self.conv.tenant,
                items=items,
                status="pending",
            )
            wa_client.send_text(
                self.to,
                f"🎉 Order placed! Your reference is *{str(order.id)[:8].upper()}*.\n\n"
                f"*{self.conv.tenant.name}* will confirm shortly. "
                "We'll send you updates right here on WhatsApp."
            )
            self.conv.transition("idle")

        elif "cancel" in choice:
            wa_client.send_text(self.to, "Order cancelled. Returning to menu.")
            self._show_menu()

        else:
            wa_client.send_text(self.to, "Please tap Confirm or Cancel.")

    # ------------------------------------------------------------------
    # Consult flow
    # ------------------------------------------------------------------

    def _handle_collecting_symptoms(self, message: dict):
        symptoms = self._extract_text(message).strip()
        if not symptoms:
            wa_client.send_text(self.to, "Please describe your symptoms.")
            return

        # Find first available doctor
        doctor = self._find_available_doctor()
        self.conv.type = "consult"
        self.conv.save(update_fields=["type", "updated_at"])

        session = ConsultSession.objects.create(
            conversation=self.conv,
            patient=self.patient,
            doctor=doctor,
            symptoms=symptoms,
            status="queued" if not doctor else "active",
            assigned_at=timezone.now() if doctor else None,
        )

        if doctor:
            # Mark doctor unavailable
            doctor.is_available = False
            doctor.save(update_fields=["is_available", "last_active"])

            wa_client.send_text(
                self.to,
                f"✅ You've been connected with *Dr. {doctor.full_name}*.\n\n"
                "The doctor will respond shortly. You can also request a voice or video "
                "call by typing *call* or *video*."
            )
            from django_q.tasks import async_task
            async_task("whatsapp_bot.tasks.notify_doctor_new_consult", str(session.id))

            self.conv.transition("consulting")
        else:
            # Queue the patient
            queue_pos = ConsultSession.objects.filter(status="queued").count()
            session.queue_position = queue_pos
            session.save(update_fields=["queue_position"])

            wa_client.send_text(
                self.to,
                f"⏳ All doctors are currently with patients.\n"
                f"You're *#{queue_pos}* in the queue.\n\n"
                "We'll connect you as soon as a doctor is available."
            )
            self.conv.transition("queued")

    def _handle_consulting(self, message: dict):
        text = self._extract_text(message).strip().lower()
        if text in ("call", "voice call"):
            wa_client.send_text(
                self.to,
                "📞 Requesting a voice call with your doctor..."
            )
            from django_q.tasks import async_task
            session = self.conv.consult
            async_task("whatsapp_bot.tasks.initiate_call", str(session.id), "voice")
        elif text in ("video", "video call"):
            wa_client.send_text(self.to, "📹 Requesting a video call with your doctor...")
            from django_q.tasks import async_task
            session = self.conv.consult
            async_task("whatsapp_bot.tasks.initiate_call", str(session.id), "video")
        else:
            # Regular text message during consult — doctor sees this on dashboard
            wa_client.send_text(self.to, "✅ Message received. The doctor will respond shortly.")

    # ------------------------------------------------------------------
    # Idle / catch-all
    # ------------------------------------------------------------------

    def _handle_idle(self, message: dict):
        text = self._extract_text(message).strip()
        if self._try_account_link_otp(text):
            return
        lower = text.lower()
        if lower in ("hi", "hello", "hey", "start", "menu"):
            self._show_menu()
        else:
            wa_client.send_buttons(
                self.to,
                "How can we help you?",
                buttons=[
                    {"id": "order_meds", "title": "🛒 Order medication"},
                    {"id": "see_doctor", "title": "🩺 See a doctor"},
                    {"id": "my_orders",  "title": "📋 My orders"},
                ]
            )
            self.conv.transition("menu")

    def _handle_unknown(self, message: dict):
        self._show_menu()

    # ------------------------------------------------------------------
    # Account link via WhatsApp OTP
    # ------------------------------------------------------------------

    def _try_account_link_otp(self, text: str) -> bool:
        """
        If the patient sends a 6-digit code and there's a pending account_link
        OTP for them, complete the link and return True. Otherwise return False.
        """
        if not (text.isdigit() and len(text) == 6):
            return False

        from patients.models import OTPToken, AccountLinkRequest, PatientAuth
        from django.utils import timezone as tz

        otp_obj = OTPToken.objects.filter(
            patient=self.patient,
            purpose="account_link",
            used=False,
            expires_at__gt=tz.now(),
        ).first()

        if not otp_obj:
            return False

        if otp_obj.token_hash != OTPToken.hash_token(text):
            wa_client.send_text(self.to, "❌ That code is incorrect. Please try again.")
            return True

        otp_obj.used = True
        otp_obj.save(update_fields=["used"])

        # Find the pending link request
        link_req = AccountLinkRequest.objects.filter(
            wa_patient=self.patient, wa_confirmed=False
        ).select_related("web_patient").first()

        if not link_req:
            wa_client.send_text(self.to, "⚠️ Link request expired. Please restart from the web app.")
            return True

        link_req.wa_confirmed = True
        link_req.save(update_fields=["wa_confirmed"])

        if link_req.web_confirmed:
            # Both sides confirmed — merge accounts
            web_patient = link_req.web_patient
            web_patient.set_wa_number(self.patient.get_wa_number())
            web_patient.save()
            # Transfer conversations to web patient
            self.patient.conversations.update(patient=web_patient)
            self.patient.orders.update(patient=web_patient)
            self.patient.consult_sessions.update(patient=web_patient)
            self.patient.delete()

            wa_client.send_text(
                web_patient.get_wa_number(),
                "✅ Your WhatsApp has been linked to your OyaTalk web account!\n\n"
                "You can now access your full history at oyatalk.ng."
            )
        else:
            wa_client.send_text(
                self.to,
                "✅ WhatsApp confirmed! Your web account needs to confirm the link too.\n\n"
                "Check your email or log in to the web app to complete linking."
            )
        return True

    # ------------------------------------------------------------------
    # Routing helpers
    # ------------------------------------------------------------------

    def _find_nearest_pharmacy(self):
        """
        Find nearest approved pharmacy using Haversine distance on decimal fields.
        Upgrade to PostGIS ST_Distance when available.
        """
        if not (self.patient.latitude and self.patient.longitude):
            return Tenant.objects.filter(
                type="pharmacy", kyc_status="approved", is_active=True
            ).first()

        import math

        def haversine(lat1, lon1, lat2, lon2):
            R = 6371
            dlat = math.radians(float(lat2) - float(lat1))
            dlon = math.radians(float(lon2) - float(lon1))
            a = (math.sin(dlat/2)**2 +
                 math.cos(math.radians(float(lat1))) *
                 math.cos(math.radians(float(lat2))) *
                 math.sin(dlon/2)**2)
            return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

        pharmacies = Tenant.objects.filter(
            type="pharmacy", kyc_status="approved", is_active=True,
            latitude__isnull=False, longitude__isnull=False
        )
        nearest = None
        min_dist = float("inf")
        for p in pharmacies:
            dist = haversine(
                self.patient.latitude, self.patient.longitude,
                p.latitude, p.longitude
            )
            if dist < min_dist:
                min_dist = dist
                nearest = p
        return nearest

    def _find_available_doctor(self):
        from tenants.models import PlatformUser
        return PlatformUser.objects.filter(
            role="doctor",
            is_available=True,
            is_active=True,
            tenant__kyc_status="approved",
            tenant__is_active=True,
        ).order_by("last_active").first()

    def _show_recent_orders(self):
        orders = self.patient.orders.order_by("-ordered_at")[:3]
        if not orders:
            wa_client.send_text(self.to, "You haven't placed any orders yet.")
            self._show_menu()
            return
        lines = []
        for o in orders:
            lines.append(
                f"• *{str(o.id)[:8].upper()}* — {o.get_status_display()} "
                f"({o.ordered_at:%d %b %Y})"
            )
        wa_client.send_text(
            self.to,
            "📋 *Your recent orders:*\n\n" + "\n".join(lines) +
            "\n\nVisit the web app to see full details."
        )
        self.conv.transition("idle")

    # ------------------------------------------------------------------
    # Message parsing helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_text(message: dict) -> str:
        msg_type = message.get("type", "text")
        if msg_type == "text":
            return message.get("text", {}).get("body", "")
        if msg_type == "interactive":
            interactive = message.get("interactive", {})
            itype = interactive.get("type")
            if itype == "button_reply":
                return interactive.get("button_reply", {}).get("title", "")
            if itype == "list_reply":
                return interactive.get("list_reply", {}).get("title", "")
        return ""

    @staticmethod
    def _extract_button_id(message: dict) -> str:
        interactive = message.get("interactive", {})
        itype = interactive.get("type", "")
        if itype == "button_reply":
            return interactive.get("button_reply", {}).get("id", "")
        if itype == "list_reply":
            return interactive.get("list_reply", {}).get("id", "")
        return ""
