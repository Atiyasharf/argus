from cryptography.fernet import Fernet, InvalidToken

from api import config


class EncryptionKeyUnavailable(ValueError):
    """Raised when `SCHEDULE_ENCRYPTION_KEY` is unset or malformed - the
    message is shown directly to the caller (e.g. a 400 on creating a
    'db'-type schedule) rather than surfacing as a raw crypto stack trace."""


def _fernet() -> Fernet:
    key = config.SCHEDULE_ENCRYPTION_KEY
    if not key:
        raise EncryptionKeyUnavailable(
            "SCHEDULE_ENCRYPTION_KEY is not set on the server - a database schedule needs it to "
            "encrypt the connection string at rest. Generate one with: python -c \"from "
            "cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\" and set it "
            "as an environment variable on the api and worker services."
        )
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except ValueError as exc:
        raise EncryptionKeyUnavailable(
            "SCHEDULE_ENCRYPTION_KEY is set but isn't a valid Fernet key (must be 32 urlsafe-base64 "
            "bytes) - regenerate one with Fernet.generate_key()."
        ) from exc


def encrypt_dsn(dsn: str) -> bytes:
    return _fernet().encrypt(dsn.encode())


def decrypt_dsn(token: bytes) -> str:
    try:
        return _fernet().decrypt(bytes(token)).decode()
    except InvalidToken as exc:
        raise EncryptionKeyUnavailable(
            "Could not decrypt this schedule's stored connection string - SCHEDULE_ENCRYPTION_KEY "
            "may have changed since it was created."
        ) from exc
