"""
Utilitários de assinatura e verificação RSA (PKCS1v1.5 + SHA-256).

Envelope padrão do sistema:
    { "payload": {...}, "signature": "<base64>" }

Dependência: pycryptodome
"""
import json
import base64

from Crypto.PublicKey import RSA
from Crypto.Signature import pkcs1_15
from Crypto.Hash import SHA256


# ── Carregamento de chaves ────────────────────────────────────────────────────

def load_private_key(path: str) -> RSA.RsaKey:
    """Carrega chave RSA privada de um arquivo PEM."""
    with open(path, "rb") as f:
        return RSA.import_key(f.read())


def load_public_key(path: str) -> RSA.RsaKey:
    """Carrega chave RSA pública de um arquivo PEM."""
    with open(path, "rb") as f:
        return RSA.import_key(f.read())


# ── Assinatura e verificação ──────────────────────────────────────────────────

def sign_message(payload: dict, private_key: RSA.RsaKey) -> str:
    """Assina o payload com RSA-PKCS1v1.5 e retorna a assinatura em Base64.

    Serializa com ``sort_keys=True`` para garantir bytes idênticos
    na assinatura e na verificação.
    """
    payload_bytes = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    h = SHA256.new(payload_bytes)
    signature = pkcs1_15.new(private_key).sign(h)
    return base64.b64encode(signature).decode("utf-8")


def verify_signature(payload: dict, signature_b64: str, public_key: RSA.RsaKey) -> bool:
    """Verifica assinatura RSA-PKCS1v1.5 contra o payload. Retorna bool."""
    try:
        payload_bytes = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        h = SHA256.new(payload_bytes)
        signature = base64.b64decode(signature_b64)
        pkcs1_15.new(public_key).verify(h, signature)
        return True
    except (ValueError, TypeError):
        return False


# ── Envelope assinado ─────────────────────────────────────────────────────────

def build_envelope(payload: dict, private_key: RSA.RsaKey) -> dict:
    """Empacota payload com sua assinatura RSA no formato padrão do sistema."""
    return {
        "payload":   payload,
        "signature": sign_message(payload, private_key),
    }


def validate_envelope(envelope: dict, public_key: RSA.RsaKey) -> dict | None:
    """Valida o envelope e retorna o payload se a assinatura for válida, None caso contrário."""
    if "payload" not in envelope or "signature" not in envelope:
        return None
    if verify_signature(envelope["payload"], envelope["signature"], public_key):
        return envelope["payload"]
    return None
