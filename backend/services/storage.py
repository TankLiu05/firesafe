from minio import Minio
from urllib3 import PoolManager, Timeout

from config import settings


class StorageService:
    def __init__(self) -> None:
        self.bucket = settings.minio_bucket
        self.client = Minio(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secure=settings.minio_secure,
            http_client=PoolManager(timeout=Timeout(connect=2.0, read=5.0), retries=False),
        )

    def ensure_bucket(self) -> None:
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)


storage_service = StorageService()
