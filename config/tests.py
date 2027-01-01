from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from config.settings import _parse_allowed_hosts
from config.storage import media_storage_configuration


class MediaStorageConfigurationTests(SimpleTestCase):
    def test_missing_cloudinary_credentials_uses_local_storage(self):
        backend, cloudinary_settings = media_storage_configuration({})

        self.assertEqual(
            backend,
            {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        )
        self.assertIsNone(cloudinary_settings)

    def test_complete_cloudinary_credentials_select_cloud_storage(self):
        environment = {
            "CLOUDINARY_CLOUD_NAME": "test-cloud",
            "CLOUDINARY_API_KEY": "test-api-key",
            "CLOUDINARY_API_SECRET": "test-api-secret",
        }

        backend, cloudinary_settings = media_storage_configuration(environment)

        self.assertEqual(
            backend,
            {
                "BACKEND": (
                    "cloudinary_storage.storage.MediaCloudinaryStorage"
                )
            },
        )
        self.assertEqual(
            cloudinary_settings,
            {
                "CLOUD_NAME": "test-cloud",
                "API_KEY": "test-api-key",
                "API_SECRET": "test-api-secret",
            },
        )

    def test_partial_cloudinary_credentials_fail_explicitly(self):
        with self.assertRaisesMessage(
            ImproperlyConfigured,
            "CLOUDINARY_API_SECRET",
        ):
            media_storage_configuration(
                {
                    "CLOUDINARY_CLOUD_NAME": "test-cloud",
                    "CLOUDINARY_API_KEY": "test-api-key",
                }
            )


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
