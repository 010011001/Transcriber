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

def generate_presigned_upload_url(task_id: str, filename: str, content_type: str, expires_in: int = 3600):
    client = _get_r2_client()
    object_key = f"uploads/{task_id}_{filename}"
    
    try:
        url = client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": settings.R2_BUCKET_NAME,
                "Key": object_key,
                "ContentType": content_type,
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
