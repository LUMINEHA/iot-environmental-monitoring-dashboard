from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Dht11, Incident


class AuthenticatedTestCase(TestCase):
    """Base class: one logged-in operator, external alerts mocked."""

    def setUp(self):
        self.user = User.objects.create_user("operator", password="pw-for-tests-123")
        self.client.force_login(self.user)
        # Never call Telegram or Twilio during tests
        telegram = patch("DHT.api.send_telegram", return_value=True)
        whatsapp = patch("DHT.api.send_whatsapp_alert", return_value=True)
        self.telegram = telegram.start()
        self.whatsapp = whatsapp.start()
        self.addCleanup(telegram.stop)
        self.addCleanup(whatsapp.stop)

    def post_reading(self, temp, hum=50.0):
        return self.client.post("/api/post", {"temp": temp, "hum": hum})


class AccessControlTests(TestCase):
    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    def test_api_list_requires_login(self):
        self.assertEqual(self.client.get("/api/").status_code, 403)

    def test_api_post_requires_login(self):
        response = self.client.post("/api/post", {"temp": 5, "hum": 40})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Dht11.objects.count(), 0)

    def test_latest_reading_requires_login(self):
        Dht11.objects.create(temp=4.0, hum=40.0)
        response = self.client.get(reverse("latest_json"))
        self.assertNotEqual(response.status_code, 200)


class IncidentLogicTests(AuthenticatedTestCase):
    def test_reading_in_range_creates_no_incident(self):
        self.assertEqual(self.post_reading(5.0).status_code, 201)
        self.assertEqual(Incident.objects.count(), 0)
        self.telegram.assert_not_called()

    def test_out_of_range_readings_open_and_update_one_incident(self):
        self.post_reading(9.5)
        self.post_reading(12.0)
        self.post_reading(10.0)
        incident = Incident.objects.get()
        self.assertTrue(incident.is_open)
        self.assertEqual(incident.counter, 3)
        self.assertEqual(incident.max_temp, 12.0)

    def test_reading_below_minimum_opens_incident(self):
        self.post_reading(-1.0)
        self.assertTrue(Incident.objects.get().is_open)

    def test_back_in_range_closes_incident(self):
        self.post_reading(11.0)
        self.post_reading(5.0)
        incident = Incident.objects.get()
        self.assertFalse(incident.is_open)
        self.assertIsNotNone(incident.end_at)

    def test_boundaries_are_inside_the_range(self):
        self.post_reading(0.0)
        self.post_reading(8.0)
        self.assertEqual(Incident.objects.count(), 0)


class AlertTests(AuthenticatedTestCase):
    @override_settings(ALERT_EMAIL_RECIPIENTS=["alerts@example.com"])
    def test_out_of_range_sends_email_telegram_and_whatsapp(self):
        self.post_reading(15.0)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alerts@example.com"])
        self.assertIn("15.0", mail.outbox[0].body)
        self.telegram.assert_called_once()
        self.whatsapp.assert_called_once()

    @override_settings(ALERT_EMAIL_RECIPIENTS=[])
    def test_no_email_without_configured_recipient(self):
        self.post_reading(15.0)
        self.assertEqual(len(mail.outbox), 0)

    def test_non_utf8_console_does_not_break_alerts(self):
        """Regression: print() with emojis crashed on Windows consoles (cp1252)."""
        import io
        import sys
        cp1252_console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with patch.object(sys, "stdout", cp1252_console):
            response = self.post_reading(15.0)
        self.assertEqual(response.status_code, 201)
        self.telegram.assert_called_once()

    def test_alert_failure_does_not_lose_the_reading(self):
        self.telegram.side_effect = RuntimeError("network down")
        self.assertEqual(self.post_reading(15.0).status_code, 201)
        self.assertEqual(Dht11.objects.count(), 1)


@override_settings(TELEGRAM_BOT_TOKEN="", TELEGRAM_CHAT_ID="",
                   TWILIO_ACCOUNT_SID="", TWILIO_AUTH_TOKEN="")
class NotificationHelperTests(TestCase):
    def test_helpers_are_disabled_without_credentials(self):
        from .utils import send_telegram, send_whatsapp_alert
        with patch("DHT.utils.requests.post") as http_post:
            self.assertFalse(send_telegram("test"))
            http_post.assert_not_called()
        self.assertFalse(send_whatsapp_alert("test"))


class OperatorAcknowledgementTests(AuthenticatedTestCase):
    def test_operator_can_acknowledge_open_incident(self):
        self.post_reading(11.0)
        response = self.client.post(
            reverse("incident_update"),
            {"op": 2, "ack": True, "comment": "Door closed"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        incident = Incident.objects.get()
        self.assertTrue(incident.op2_ack)
        self.assertEqual(incident.op2_comment, "Door closed")

    def test_acknowledgement_without_open_incident_is_rejected(self):
        response = self.client.post(
            reverse("incident_update"), {"op": 1, "ack": True},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_csrf_token_is_required_like_in_a_real_browser(self):
        """The dashboard JavaScript must send the CSRF token."""
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.user)
        Incident.objects.create(is_open=True)
        response = browser.post(reverse("incident_update"), {"op": 1, "ack": True},
                                content_type="application/json")
        self.assertEqual(response.status_code, 403)

    def test_dashboard_script_sends_csrf_token(self):
        from pathlib import Path
        from django.conf import settings
        script = (Path(settings.BASE_DIR) / "static/js/dashboard.js").read_text(encoding="utf-8")
        self.assertIn("X-CSRFToken", script)


class ExportTests(AuthenticatedTestCase):
    def test_sensor_csv_export(self):
        Dht11.objects.create(temp=4.5, hum=60.0)
        response = self.client.get(reverse("export_sensor_data_csv"))
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn("4.5", response.content.decode())

    def test_sensor_json_export_with_date_filter(self):
        Dht11.objects.create(temp=4.5, hum=60.0)
        response = self.client.get(reverse("export_sensor_data_json"),
                                   {"start_date": "2000-01-01"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_incident_csv_export(self):
        Incident.objects.create(is_open=False, counter=2, max_temp=10.0)
        response = self.client.get(reverse("incident_export_csv"))
        self.assertEqual(response.status_code, 200)


class AdminPanelTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user("supervisor", password="pw-for-tests-123",
                                              is_staff=True)

    def test_staff_login_redirects_to_custom_admin_panel(self):
        response = self.client.post(reverse("login"),
                                    {"username": "supervisor", "password": "pw-for-tests-123"})
        self.assertEqual(response.status_code, 302)
        panel = self.client.get(response["Location"])
        self.assertTemplateUsed(panel, "admin_panel.html")

    def test_staff_can_create_operator_from_panel(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("admin_panel"), {
            "username": "newop", "email": "newop@example.com", "password": "pw-for-tests-123",
        })
        self.assertEqual(response.json()["status"], "success")
        self.assertTrue(User.objects.filter(username="newop", is_staff=False).exists())

    def test_staff_can_delete_incident_from_panel(self):
        self.client.force_login(self.staff)
        incident = Incident.objects.create(is_open=False)
        response = self.client.post(reverse("admin_panel"),
                                    {"delete_incident": "1", "incident_id": incident.pk})
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Incident.objects.exists())

    def test_non_staff_cannot_open_admin_panel(self):
        User.objects.create_user("operator", password="pw-for-tests-123")
        self.client.login(username="operator", password="pw-for-tests-123")
        response = self.client.get(reverse("admin_panel"))
        self.assertEqual(response.status_code, 302)
