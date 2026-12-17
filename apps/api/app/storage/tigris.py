import base64
import uuid
from pathlib import Path
import boto3
from botocore.config import Config as BotoConfig

from app.config import get_settings
from app.schemas.models import AttachmentMeta

LOCAL_UPLOAD_DIR = Path(__file__).resolve().parents[2] / ".local_uploads"


class StorageService:
    """Tigris (S3-compatible on Fly.io) storage with automatic local disk fallback."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._s3 = None
        if self.settings.tigris_enabled:
            self._s3 = boto3.client(
                "s3",
                endpoint_url=self.settings.aws_endpoint_url_s3,
                aws_access_key_id=self.settings.aws_access_key_id,
                aws_secret_access_key=self.settings.aws_secret_access_key,
                region_name=self.settings.aws_region,
                config=BotoConfig(signature_version="s3v4"),
            )
        else:
            LOCAL_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    @property
    def mode(self) -> str:
        return "tigris" if self._s3 is not None else "local"

    def upload_bytes(self, data: bytes, filename: str, content_type: str) -> AttachmentMeta:
        safe_name = Path(filename).name.replace(" ", "_")
        key = f"intents/{uuid.uuid4().hex}_{safe_name}"

        if self._s3 is not None:
            self._s3.put_object(
                Bucket=self.settings.bucket_name,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        else:
            target = LOCAL_UPLOAD_DIR / key
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        return AttachmentMeta(
            key=key,
            filename=safe_name,
            content_type=content_type or "application/octet-stream",
            size=len(data),
        )

    def read_bytes(self, key: str) -> bytes | None:
        if self._s3 is not None:
            try:
                resp = self._s3.get_object(Bucket=self.settings.bucket_name, Key=key)
                return resp["Body"].read()
            except Exception:
                return None
        target = LOCAL_UPLOAD_DIR / key
        if target.exists():
            return target.read_bytes()
        return None

    def read_for_llm(self, meta: AttachmentMeta) -> dict | None:
        """Return either a base64 image payload or decoded text preview for the agent."""
        raw = self.read_bytes(meta.key)
        if not raw:
            return None
        if meta.content_type.startswith("image/"):
            b64 = base64.b64encode(raw).decode("ascii")
            return {
                "kind": "image",
                "filename": meta.filename,
                "data_url": f"data:{meta.content_type};base64,{b64}",
            }
        # Attempt UTF-8 decode for text/markdown/json/csv files
        try:
            text = raw.decode("utf-8", errors="ignore")[:6000]
            if text.strip():
                return {"kind": "text", "filename": meta.filename, "text": text}
        except Exception:
            pass
        return None
