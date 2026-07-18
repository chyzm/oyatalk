"""
Termii WhatsApp API client.
Replaces the Meta Cloud API client entirely.
Same interface — the state machine calls the same methods.
"""
import requests
from django.conf import settings


class TermiiClient:
    def __init__(self):
        self.api_key   = settings.TERMII_API_KEY
        self.device_id = settings.TERMII_DEVICE_ID
        self.base_url  = settings.TERMII_BASE_URL  # https://api.ng.termii.com

    def _post(self, endpoint: str, payload: dict) -> dict:
        url = f"{self.base_url}{endpoint}"
        payload["api_key"] = self.api_key
        resp = requests.post(url, json=payload,
                             headers={"Content-Type": "application/json"},
                             timeout=10)
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Core — send a plain WhatsApp text message
    # ------------------------------------------------------------------

    def send_text(self, to: str, body: str) -> dict:
        """
        Sends a WhatsApp message to a patient.
        `to` must be in international format without +: e.g. 2348012345678
        """
        return self._post("/api/sms/send", {
            "to":      self._normalise(to),
            "from":    self.device_id,
            "sms":     body,
            "type":    "plain",
            "channel": "whatsapp",
        })

    # ------------------------------------------------------------------
    # Buttons — Termii WhatsApp doesn't support native interactive
    # buttons like Meta does. We simulate them with numbered text options.
    # ------------------------------------------------------------------

    def send_buttons(self, to: str, body: str, buttons: list[dict]) -> dict:
        """
        Termii doesn't have a button API — we send a numbered list as text.
        The state machine already handles text replies like "1" or "order".
        """
        lines = [body, ""]
        for i, btn in enumerate(buttons, 1):
            lines.append(f"{i}. {btn['title']}")
        lines.append("\nReply with a number or keyword.")
        return self.send_text(to, "\n".join(lines))

    def send_list(self, to: str, body: str, button_label: str,
                  sections: list[dict]) -> dict:
        """Same fallback — numbered text list."""
        lines = [body, ""]
        counter = 1
        for section in sections:
            if section.get("title"):
                lines.append(f"*{section['title']}*")
            for row in section.get("rows", []):
                lines.append(f"{counter}. {row['title']}")
                if row.get("description"):
                    lines.append(f"   {row['description']}")
                counter += 1
        lines.append("\nReply with a number to choose.")
        return self.send_text(to, "\n".join(lines))

    # ------------------------------------------------------------------
    # Location request — text fallback (Termii has no location button)
    # ------------------------------------------------------------------

    def send_location_request(self, to: str, body: str) -> dict:
        msg = (f"{body}\n\n"
               "📍 Please type your city or area "
               "(e.g. *Ikeja, Lagos* or *Wuse 2, Abuja*).\n\n"
               "Or share your WhatsApp location:\n"
               "Tap the 📎 attachment icon → Location → Send Your Current Location.")
        return self.send_text(to, msg)

    # ------------------------------------------------------------------
    # OTP — use Termii's Token API (they generate + verify for you)
    # ------------------------------------------------------------------

    def send_otp(self, to: str, pin_attempts: int = 3,
                 pin_time_to_live: int = 10, pin_length: int = 6) -> dict:
        """
        Termii generates and sends the OTP for you via WhatsApp.
        Returns a `pinId` — store this to verify later.
        """
        return self._post("/api/sms/otp/send", {
            "to":               self._normalise(to),
            "from":             self.device_id,
            "channel":          "whatsapp",
            "message_type":     "NUMERIC",
            "pin_attempts":     pin_attempts,
            "pin_time_to_live": pin_time_to_live,  # minutes
            "pin_length":       pin_length,
            "pin_placeholder":  "< 1234 >",
            "message_text":     "Your OyaTalk OTP is < 1234 >. Valid for 10 minutes. Do not share.",
        })

    def verify_otp(self, pin_id: str, pin: str) -> dict:
        """
        Verify an OTP that was sent via send_otp().
        Response `verified` field is True/False.
        """
        return self._post("/api/sms/otp/verify", {
            "pin_id": pin_id,
            "pin":    pin,
        })

    # ------------------------------------------------------------------
    # Template messages (pre-approved WhatsApp templates)
    # ------------------------------------------------------------------

    def send_template(self, to: str, template_id: str,
                      data: dict, media: dict = None) -> dict:
        payload = {
            "phone_number": self._normalise(to),
            "device_id":    self.device_id,
            "template_id":  template_id,
            "data":         data,
        }
        if media:
            payload["media"] = media
        return self._post("/api/send/template", payload)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalise(phone: str) -> str:
        """
        Strip +, spaces, dashes.
        Termii wants international format without +: 2348012345678
        """
        return phone.strip().lstrip("+").replace(" ", "").replace("-", "")


wa_client = TermiiClient()