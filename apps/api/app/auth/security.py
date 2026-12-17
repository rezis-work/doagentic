import base64
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dilithium_py.ml_dsa import ML_DSA_65

from app.config import get_settings

PQ_SUITE_LABEL = "PQ-v1 · ML-DSA-65 (FIPS 204) + scrypt-512 + SHA3-512"

# Curated, tactile, memorable words for Agent Handshake Codes
WORDS = (
    "amber", "atlas", "aurora", "basalt", "birch", "breeze", "canyon", "cedar",
    "cinder", "cobalt", "comet", "copper", "coral", "crest", "cypress", "dawn",
    "drift", "dune", "echo", "ember", "falcon", "fern", "flint", "forest",
    "glacier", "harbor", "hazel", "horizon", "indigo", "ivory", "jade", "jasper",
    "juniper", "lantern", "laurel", "linen", "lotus", "lunar", "maple", "marble",
    "meadow", "mercury", "mist", "mosaic", "nebula", "oak", "obsidian", "olive",
    "onyx", "opal", "orbit", "origami", "osprey", "pebble", "pine", "prism",
    "quartz", "raven", "ridge", "river", "saffron", "sage", "sequoia", "sierra",
    "silver", "slate", "solstice", "spruce", "summit", "timber", "topaz", "velvet",
    "verbena", "voyager", "willow", "zephyr",
)

LEAD_IN_PATTERNS = (
    re.compile(r"^(?:hey\s+agent[,\s]+)", re.I),
    re.compile(r"^(?:hi|hello|yo)\s*[,\s]+", re.I),
    re.compile(r"^(?:it'?s\s+me[,\s]+)", re.I),
    re.compile(r"^(?:log\s*me\s*in(?:\s+with)?\s*[:,\s]*)", re.I),
    re.compile(r"^(?:open\s+(?:my\s+)?stage(?:\s+with)?\s*[:,\s]*)", re.I),
    re.compile(r"^(?:(?:my\s+)?(?:agent\s+|secret\s+)?(?:pass)?code(?:\s+is)?\s*[:,\s]*)", re.I),
    re.compile(r"^(?:გამარჯობა|სალამი|ჰეი\s+აგენტო)[,\s]+", re.I),
    re.compile(r"^(?:ჩემი\s+)?(?:საიდუმლო\s+)?კოდი(?:ა|\s+არის)?\s*[:,\s]*", re.I),
)


def generate_agent_code() -> str:
    w1, w2, w3 = (secrets.choice(WORDS) for _ in range(3))
    num = secrets.randbelow(9000) + 1000
    return f"{w1}-{w2}-{w3}-{num}"


def normalize_agent_code(raw_input: str) -> str:
    """
    Accept natural speech or typed codes seamlessly:
    'Hey agent, my code is Amber Cedar Origami 4820!' -> 'amber-cedar-origami-4820'
    """
    text = raw_input.strip()
    changed = True
    while changed:
        changed = False
        for pat in LEAD_IN_PATTERNS:
            updated = pat.sub("", text).strip()
            if updated != text:
                text = updated
                changed = True

    text = text.lower()
    # Allow Latin, Georgian Mkhedruli (ა-ჰ), and digits — so Georgian custom codes work too!
    text = re.sub(r"[^a-z0-9\u10d0-\u10fa]+", "-", text).strip("-")
    return text


# ---------- Post-Quantum Hardened Lookup & KDF (Grover-Resistant 512-bit) ----------


def code_lookup_digest(normalized_code: str) -> str:
    """HMAC-SHA3-512 lookup digest (256-bit post-quantum security against Grover's algorithm)."""
    secret = get_settings().auth_secret_key.encode("utf-8")
    return "pq1:" + hmac.new(secret, normalized_code.encode("utf-8"), hashlib.sha3_512).hexdigest()


def legacy_code_lookup_digest(normalized_code: str) -> str:
    """Legacy v0 HMAC-SHA256 lookup for seamless transparent upgrade of pre-PQ accounts."""
    secret = get_settings().auth_secret_key.encode("utf-8")
    return hmac.new(secret, normalized_code.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_agent_code(normalized_code: str) -> str:
    """
    Post-quantum hardened code hash:
    32-byte salt + high-work scrypt (N=32768, 512-bit dklen=64) domain-bound with SHA3-512.
    """
    salt = secrets.token_bytes(32)
    preimage = hashlib.sha3_512(salt + b"|do-agentic-pq1|" + normalized_code.encode("utf-8")).digest()
    dk = hashlib.scrypt(
        preimage,
        salt=salt,
        n=2**15,
        r=8,
        p=1,
        maxmem=64 * 1024 * 1024,
        dklen=64,
    )
    return f"pq1$scrypt-sha3-512${salt.hex()}${dk.hex()}"


def verify_agent_code(normalized_code: str, stored_hash: str) -> bool:
    try:
        if stored_hash.startswith("pq1$scrypt-sha3-512$"):
            _, _, salt_hex, dk_hex = stored_hash.split("$", 3)
            salt = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(dk_hex)
            preimage = hashlib.sha3_512(
                salt + b"|do-agentic-pq1|" + normalized_code.encode("utf-8")
            ).digest()
            actual = hashlib.scrypt(
                preimage,
                salt=salt,
                n=2**15,
                r=8,
                p=1,
                maxmem=64 * 1024 * 1024,
                dklen=64,
            )
            return hmac.compare_digest(actual, expected)

        # Legacy v0 scrypt verification (transparently upgraded to pq1 on login)
        salt_hex, dk_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(
            normalized_code.encode("utf-8"),
            salt=salt,
            n=2**14,
            r=8,
            p=1,
            dklen=32,
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def is_pq_hash(stored_hash: str) -> bool:
    return stored_hash.startswith("pq1$scrypt-sha3-512$")


# ---------- Post-Quantum Session Tokens (512-bit CSPRNG + SHA3-512 + NIST FIPS 204 ML-DSA-65) ----------


def mint_session_token() -> tuple[str, str]:
    """Generate a 512-bit (64-byte) session token and its SHA3-512 digest."""
    raw = f"doa_pq1_{secrets.token_urlsafe(64)}"
    return raw, hash_session_token(raw)


def hash_session_token(raw_token: str) -> str:
    if raw_token.startswith("doa_pq1_"):
        return "pq1:" + hashlib.sha3_512(raw_token.encode("utf-8")).hexdigest()
    # Backward compatibility for any v0 session token during transition
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_ml_dsa_keypair() -> tuple[bytes, bytes]:
    """Generate a NIST FIPS 204 ML-DSA-65 (Dilithium3) post-quantum signing keypair."""
    pk, sk = ML_DSA_65.keygen()
    return pk, sk


def build_session_attestation(user_id: str, token_hash: str, expires_epoch: int) -> bytes:
    return f"do-agentic:pq1:session:{user_id}:{token_hash}:{expires_epoch}".encode("utf-8")


def sign_session_pq(secret_key: bytes, user_id: str, token_hash: str, expires_epoch: int) -> bytes:
    msg = build_session_attestation(user_id, token_hash, expires_epoch)
    return ML_DSA_65.sign(secret_key, msg)


def verify_session_pq(
    public_key: bytes,
    signature: bytes,
    user_id: str,
    token_hash: str,
    expires_epoch: int,
) -> bool:
    try:
        msg = build_session_attestation(user_id, token_hash, expires_epoch)
        return bool(ML_DSA_65.verify(public_key, msg, signature))
    except Exception:
        return False


class SlidingWindowRateLimiter:
    """Simple per-IP rate limiter preventing brute-force guessing on agent handshakes."""

    def __init__(self, max_requests: int = 15, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        recent = [t for t in self._hits[key] if t > cutoff]
        if len(recent) >= self.max_requests:
            self._hits[key] = recent
            return False
        recent.append(now)
        self._hits[key] = recent
        return True


handshake_limiter = SlidingWindowRateLimiter(max_requests=15, window_seconds=60)


# ---------- Living Secret Prompt: Handle Normalization & AES-256-GCM Encryption ----------


def normalize_handle(raw: str) -> str:
    """Normalize a user handle (supports Latin & Georgian Mkhedruli script, strips leading @)."""
    text = raw.strip().lstrip("@").lower()
    text = re.sub(r"[^a-z0-9\u10d0-\u10fa_-]+", "-", text).strip("-_")
    return text[:32]


def _prompt_aes_key() -> bytes:
    secret = get_settings().auth_secret_key.encode("utf-8")
    return hashlib.sha3_256(secret + b"|do-agentic:living-secret-prompt:v1").digest()


def encrypt_secret_prompt(plaintext: str) -> str:
    """Encrypt the owner's Living Secret Prompt at rest with AES-256-GCM."""
    nonce = secrets.token_bytes(12)
    ct = AESGCM(_prompt_aes_key()).encrypt(nonce, plaintext.strip().encode("utf-8"), b"living-prompt-v1")
    return "aesgcm1:" + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_secret_prompt(ciphertext: str) -> str:
    """Decrypt a stored AES-256-GCM Living Secret Prompt."""
    if not ciphertext:
        return ""
    if not ciphertext.startswith("aesgcm1:"):
        return ciphertext
    raw = base64.urlsafe_b64decode(ciphertext[len("aesgcm1:") :].encode("ascii"))
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(_prompt_aes_key()).decrypt(nonce, ct, b"living-prompt-v1").decode("utf-8")
