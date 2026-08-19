import os
import logging
import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from app.config import settings

logger = logging.getLogger(__name__)

def _get_r2_client():
    return boto3.client(
        "s3",
        endpoint_url=settings.R2_ENDPOINT_URL,
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        config=Config(signature_version="s3v4"),
        region_name="auto",
    )

def generate_presigned_upload_url(
    task_id: str,
    filename: str,
    content_type: str,
    content_length: int,
    expires_in: int = 3600,
):
    """Sign an upload URL that R2 itself will hold to a fixed byte count.

    content_length is REQUIRED and is part of the signature. Before 2026-08-20
    only content-type and host were signed, which made the server's size limit a
    promise rather than a rule: a caller could declare 1 MB, pass validation, and
    then PUT any volume they liked to the URL for the next hour. Nothing verified
    the real size afterwards, and R2 is a cost-capped free tier.

    Measured against real R2 with a URL signed for 100 bytes:
      honest 100-byte body, header 100      -> 200, stored 100
      5 MB body with an honest 5 MB header  -> 403, nothing stored
      5 MB body lying that it is 100        -> 200, but only 100 bytes stored
    So the signed length is a ceiling that cannot be exceeded either way — R2
    refuses the request or reads no further than the signature allows.

    The browser sets Content-Length itself from the File and cannot forge it
    (it is a forbidden header), so an honest client always matches.
    """
    client = _get_r2_client()
    object_key = f"uploads/{task_id}_{filename}"

    try:
        url = client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": settings.R2_BUCKET_NAME,
                "Key": object_key,
                "ContentType": content_type,
                "ContentLength": int(content_length),
            },
            ExpiresIn=expires_in,
        )
        return url, object_key
    except ClientError as e:
        logger.error(f"Error generating presigned URL: {e}")
        raise

def download_from_r2(object_key: str, local_path: str):
    client = _get_r2_client()
    try:
        with open(local_path, "wb") as f:
            client.download_fileobj(settings.R2_BUCKET_NAME, object_key, f)
    except ClientError as e:
        logger.error(f"Error downloading from R2: {e}")
        if os.path.exists(local_path):
            os.remove(local_path)
        raise

def delete_from_r2(object_key: str):
    client = _get_r2_client()
    try:
        client.delete_object(Bucket=settings.R2_BUCKET_NAME, Key=object_key)
    except ClientError as e:
        logger.error(f"Error deleting from R2: {e}")
        raise


def get_object_size(object_key: str) -> int:
    """Actual stored size in bytes, or -1 if the object is not there.

    Defence in depth behind the signed content-length: this is what finalize
    checks before a worker and the user's credits are spent on the file.
    """
    client = _get_r2_client()
    try:
        return int(client.head_object(Bucket=settings.R2_BUCKET_NAME, Key=object_key)["ContentLength"])
    except ClientError:
        return -1


def delete_object(object_key: str) -> bool:
    """Remove an object. Used to bin an upload that failed validation."""
    client = _get_r2_client()
    try:
        client.delete_object(Bucket=settings.R2_BUCKET_NAME, Key=object_key)
        return True
    except ClientError as e:
        logger.error(f"Failed to delete R2 object {object_key}: {e}")
        return False
