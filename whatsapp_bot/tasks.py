"""
Async tasks — WA notifications, call brokering, geocoding.
Run via Django-Q2 worker: python manage.py qcluster
"""
import logging

logger = logging.getLogger(__name__)


def notify_doctor_new_consult(session_id: str):
    from consults.models import ConsultSession
    from tenants.models import PlatformUser
    from whatsapp_bot.client import wa_client

    try:
        session = ConsultSession.objects.select_related("patient").get(id=session_id)
    except ConsultSession.DoesNotExist:
        logger.error(f"ConsultSession {session_id} not found")
        return

    # Short prefix used as button ID (max 20 chars for WA button IDs is 256, fine)
    session_prefix = str(session.id)[:8]
    patient = session.patient
    symptoms_text = f"\n📋 *Symptoms:* {session.symptoms}" if session.symptoms else ""

    body = (
        f"🔔 *New patient in queue*\n\n"
        f"*Patient:* {patient.alias}{symptoms_text}\n\n"
        f"Tap *Accept* to take this consultation."
    )

    available_doctors = PlatformUser.objects.filter(
        role="doctor", is_active=True, is_available=True
    ).exclude(phone="")

    notified = 0
    for doctor in available_doctors:
        try:
            wa_client.send_buttons(
                to=doctor.phone,
                body=body,
                buttons=[{"id": f"accept_{session_prefix}", "title": "Accept patient"}],
            )
            notified += 1
        except Exception as e:
            logger.warning(f"Could not notify doctor {doctor.full_name}: {e}")

    logger.info(f"Notified {notified} doctor(s) of session {session_id}")

    # Push live queue count to connected doctor dashboards
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        from dashboard.consumers import QUEUE_GROUP
        channel_layer = get_channel_layer()
        if channel_layer:
            queue_count = ConsultSession.objects.filter(status="queued").count()
            async_to_sync(channel_layer.group_send)(
                QUEUE_GROUP,
                {"type": "queue.update", "queue_count": queue_count, "active_session_id": None},
            )
    except Exception as e:
        logger.debug(f"WebSocket broadcast skipped: {e}")


def initiate_call(session_id: str, call_type: str):
    from consults.models import ConsultSession
    from calls.models import CallLog
    from patients.models import encrypt_number
    from whatsapp_bot.client import wa_client

    try:
        session = ConsultSession.objects.select_related(
            "patient", "doctor"
        ).get(id=session_id)

        patient_number = session.patient.get_wa_number()
        doctor_number = session.doctor.phone

        call = CallLog.objects.create(
            consult_session=session,
            call_type=call_type,
            patient_wa_number_encrypted=encrypt_number(patient_number),
            doctor_wa_number_encrypted=encrypt_number(doctor_number),
            status="initiated",
        )

        wa_client.send_text(
            patient_number,
            "📞 Your doctor will call you now via WhatsApp. Please accept the incoming call."
        )
        logger.info(f"Call {call.id} initiated ({call_type}) for session {session_id}")

    except ConsultSession.DoesNotExist:
        logger.error(f"ConsultSession {session_id} not found for call")


def notify_order_status(order_id: str):
    """Send a WhatsApp status update when a pharmacy changes an order's status."""
    from orders.models import MedicationOrder
    from whatsapp_bot.client import wa_client

    try:
        order = MedicationOrder.objects.select_related("patient", "tenant").get(id=order_id)
        patient_number = order.patient.get_wa_number()

        status_messages = {
            "confirmed":  f"✅ *Order confirmed* by {order.tenant.name}! We're preparing your items.",
            "ready":      f"🎉 Your order is *ready for pickup* at {order.tenant.name}.\n📍 {order.tenant.address}",
            "dispatched": "🚚 Your order is on the way!",
            "delivered":  "✅ Order *delivered*. Thank you for using OyaTalk!",
            "cancelled":  "❌ Your order has been *cancelled*. Please contact us if you need help.",
        }

        msg = status_messages.get(order.status)
        if msg and patient_number:
            wa_client.send_text(patient_number, msg)

    except MedicationOrder.DoesNotExist:
        logger.error(f"Order {order_id} not found")


def send_otp_whatsapp(patient_id: str, otp: str, purpose: str):
    """Send an OTP to the patient's WhatsApp number."""
    from patients.models import Patient
    from whatsapp_bot.client import wa_client

    purpose_labels = {
        "login":          "log in to OyaTalk",
        "account_link":   "link your WhatsApp account",
        "email_verify":   "verify your email",
        "password_reset": "reset your password",
    }

    try:
        patient = Patient.objects.get(id=patient_id)
        number = patient.get_wa_number()
        if not number:
            logger.warning(f"Patient {patient_id} has no WA number for OTP")
            return

        label = purpose_labels.get(purpose, "complete your request")
        wa_client.send_text(
            number,
            f"🔐 *Your OyaTalk OTP*\n\n"
            f"Use *{otp}* to {label}.\n\n"
            f"This code expires in 10 minutes. Do not share it with anyone."
        )
    except Patient.DoesNotExist:
        logger.error(f"Patient {patient_id} not found for OTP")


def geocode_patient_location(patient_id: str, location_text: str):
    """Geocode a text location to lat/lng using Nominatim (free, no API key)."""
    import requests
    from patients.models import Patient

    try:
        resp = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": location_text, "format": "json", "limit": 1},
            headers={"User-Agent": "OyaTalk/1.0"},
            timeout=5,
        )
        results = resp.json()
        if results:
            lat = results[0]["lat"]
            lon = results[0]["lon"]
            Patient.objects.filter(id=patient_id).update(latitude=lat, longitude=lon)
            logger.info(f"Geocoded patient {patient_id}: {lat}, {lon}")
    except Exception as e:
        logger.warning(f"Geocoding failed for patient {patient_id}: {e}")
