from django.conf import settings
from django.test import SimpleTestCase, override_settings

from config.settings import _parse_allowed_hosts


class AllowedHostsTests(SimpleTestCase):
    def test_comma_separated_hosts_are_trimmed(self):
        self.assertEqual(
            _parse_allowed_hosts(" first.example, second.example, *, , "),
            ["first.example", "second.example"],
        )

    def test_render_hostname_is_allowed_as_a_plain_hostname(self):
        self.assertIn("popyvera.onrender.com", settings.ALLOWED_HOSTS)
        response = self.client.get(
            "/health/",
            HTTP_HOST="popyvera.onrender.com",
        )

        self.assertEqual(response.status_code, 200)
        self.assertJSONEqual(response.content, {"status": "ok"})

    @override_settings(ALLOWED_HOSTS=["popyvera.onrender.com"])
    def test_unlisted_host_is_rejected(self):
        response = self.client.get(
            "/health/",
            HTTP_HOST="unlisted.example",
        )

        self.assertEqual(response.status_code, 400)
