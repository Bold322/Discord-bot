"""Эх файлыг Railway bucket-д (S3-тэй нийцтэй) хадгална."""

from __future__ import annotations

import mimetypes
import re

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from rag_worker.config import BucketSettings


def object_key(content_sha256: str, file_name: str) -> str:
    """Bucket доторх зам: rag/<агуулгын hash>/<файлын нэр>.

    Hash нь агуулгаас гардаг тул ижил файл дахин орвол ижил зам дээр бичигдэнэ.
    """
    safe_name = re.sub(r"[^\w.\-]+", "_", file_name).strip("_")[:150] or "file"
    return f"rag/{content_sha256[:16]}/{safe_name}"


class StorageError(RuntimeError):
    pass


class Storage:
    def __init__(self, settings: BucketSettings, client=None) -> None:
        self._bucket = settings.name
        self._client = client or boto3.client(
            "s3",
            endpoint_url=settings.endpoint,
            region_name=settings.region,
            aws_access_key_id=settings.access_key_id,
            aws_secret_access_key=settings.secret_access_key,
            # Railway bucket нь virtual-hosted хаяг ашигладаг: <bucket>.<endpoint>
            config=Config(s3={"addressing_style": "virtual"}),
        )

    def upload(self, key: str, data: bytes, file_name: str) -> str:
        """Файлыг хадгалаад `s3://bucket/key` хаягийг буцаана.

        Bucket нь private тул энэ хаяг шууд нээгдэхгүй: уншихдаа presigned URL үүсгэнэ.
        """
        content_type = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
        try:
            self._client.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(f"Bucket руу хадгалж чадсангүй ({exc})") from exc
        return f"s3://{self._bucket}/{key}"
