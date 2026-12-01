"""Upload de imagens para o AWS S3.

Sem efeitos colaterais no import: as credenciais vêm da configuração central
(que já carrega o ``.env``), não de ``load_dotenv`` no topo do módulo. O
``load_dotenv`` em import poluía ``os.environ`` e quebrava testes/configuração.
"""

from __future__ import annotations

import base64 as b64
import uuid

from lubribot.config.settings import get_settings
from lubribot.utils.logging import get_logger

logger = get_logger(__name__)


def _segredo(valor) -> str | None:
    if valor is None:
        return None
    if hasattr(valor, "get_secret_value"):
        return valor.get_secret_value()
    return str(valor)


def _credenciais() -> tuple[str | None, str | None, str | None, str | None]:
    cfg = get_settings()
    return (
        _segredo(cfg.aws_access_key),
        _segredo(cfg.aws_secret_key),
        cfg.aws_region,
        cfg.aws_bucket_name,
    )


def upload(base64: str, tipo: str, filename: str | None) -> str | None:
    """Envia a imagem e devolve a URL pública; ``None`` em caso de falha."""
    try:
        import boto3

        access_key, secret_key, region, bucket = _credenciais()
        if not (access_key and secret_key and region and bucket):
            logger.error("s3_credenciais_ausentes")
            return None

        s3_client = boto3.client(
            "s3",
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
        )
        image_data = b64.b64decode(base64)
        file_name = f"uploads/{tipo}/{filename}" if filename else f"uploads/{tipo}/{uuid.uuid4()}"
        s3_client.put_object(Bucket=bucket, Key=file_name, Body=image_data)
        return f"https://{bucket}.s3.{region}.amazonaws.com/{file_name}"
    except Exception:
        logger.exception("falha_no_upload_s3", extra={"tipo": tipo})
        return None
