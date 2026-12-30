"""Contact provider configuration. Only keyring references go into the database."""
import secrets
import threading

import keyring

from app import config, store

CATALOG = {
    "apollo": ("Apollo", "People search and enrichment"),
    "hunter": ("Hunter", "Domain search and verification"),
    "enrich": ("enrich.so", "Lead search and verification"),
    "prospeo": ("Prospeo", "Email lookup for enrich.so leads"),
    "bouncer": ("Bouncer", "Address verification"),
}
VERIFIERS = ("enrich", "hunter", "bouncer")
SERVICE = "CareerCompanion contacts"
_edit = threading.Lock()


def _env(name):
    return getattr(config, name.upper() + "_API_KEY")


def source(name, settings):
    ref = settings.get("key_" + name)
    if ref == "off":
        return "Disabled"
    if ref:
        return "Keyring"
    return "Environment" if _env(name) else "No key"


def configured(name, settings):
    return source(name, settings) in ("Keyring", "Environment")


def verifier(settings):
    choice = settings.get("verifier", "auto")
    if choice != "auto":
        return choice if choice in VERIFIERS and configured(choice, settings) else ""
    return next((v for v in VERIFIERS if configured(v, settings)), "")


def key(name, settings=None):
    settings = settings or store.get_settings()
    ref = settings.get("key_" + name)
    if not ref:
        return _env(name)
    if ref == "off":
        return ""
    try:
        return keyring.get_password(SERVICE, ref) or ""
    except Exception:
        return ""


def _discard(ref):
    """Best effort cleanup of a newly staged key if a save fails."""
    try:
        keyring.delete_password(SERVICE, ref)
    except Exception:
        pass


def update(name, action, value):
    if action == "verify" and name in ("auto", *VERIFIERS):
        store.save_settings({"verifier": name})
        return
    if name not in CATALOG or action not in ("save", "disable", "reset"):
        raise ValueError("Choose a contact provider and action.")
    value = value.strip()
    if action == "save" and (not value or not value.isascii() or not value.isprintable()
                             or len(value) > 1500 or " " in value):
        raise ValueError("Enter a valid API key without spaces.")
    with _edit:
        field = "key_" + name
        old = store.get_settings().get(field)
        ref = "off" if action == "disable" else ""
        if action == "save":
            ref = name + "-" + secrets.token_hex(16)
            try:
                keyring.set_password(SERVICE, ref, value)
                if keyring.get_password(SERVICE, ref) != value:
                    raise RuntimeError
            except Exception:
                _discard(ref)
                raise ValueError("Could not save the key. Unlock your system keyring and try again.") from None
        try:
            store.save_settings({field: ref})
        except Exception:
            if action == "save":
                _discard(ref)
            raise ValueError("Could not save provider settings. Check your data folder.") from None
        if old and old != "off":
            try:
                keyring.delete_password(SERVICE, old)
            except Exception:
                raise ValueError("Settings changed. The old key could not be removed from the keyring. "
                                 "Revoke it with the provider.") from None
