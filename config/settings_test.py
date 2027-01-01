
from .settings import *

DATABASES = {
    "default": {
        **DATABASES["default"],
        "NAME": "popyvera_test_db",
    }
}
