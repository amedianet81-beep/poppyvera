from collections.abc import Mapping

from django.core.exceptions import ImproperlyConfigured


_CLOUDINARY_ENVIRONMENT_VARIABLES = {
    "CLOUD_NAME": "CLOUDINARY_CLOUD_NAME",
    "API_KEY": "CLOUDINARY_API_KEY",
    "API_SECRET": "CLOUDINARY_API_SECRET",
}


def media_storage_configuration(
    environment: Mapping[str, str],
) -> tuple[dict[str, str], dict[str, str] | None]:
    cloudinary_settings = {
        setting: environment.get(variable, "").strip()
        for setting, variable in _CLOUDINARY_ENVIRONMENT_VARIABLES.items()
    }
    configured = {
        setting: bool(value)
        for setting, value in cloudinary_settings.items()
    }

    if not any(configured.values()):
        return (
            {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            None,
        )

    missing = [
        _CLOUDINARY_ENVIRONMENT_VARIABLES[setting]
        for setting, is_configured in configured.items()
        if not is_configured
    ]
    if missing:
        raise ImproperlyConfigured(
            "Cloudinary media storage requires all credentials; "
            f"missing environment variables: {', '.join(missing)}."
        )

    return (
        {"BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage"},
        cloudinary_settings,
    )
