from collections.abc import Iterator
from functools import lru_cache
from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from .settings import get_settings

URL_SECONDS = 6 * 3600


def _client(endpoint: str):
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        region_name=s.s3_region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            # Optional checksums would become signed headers the browser does not send.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 4, "mode": "standard"},
        ),
    )


def is_missing(exc: ClientError) -> bool:
    return exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NoSuchUpload", "NotFound")


class Storage:
    """S3 API only, so SeaweedFS can be swapped for any compatible service."""

    def __init__(self) -> None:
        s = get_settings()
        self.bucket = s.s3_bucket
        self.internal = _client(s.s3_endpoint)
        self.public = _client(s.s3_public_endpoint)

    def ensure_bucket(self) -> None:
        try:
            self.internal.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            if not is_missing(exc) and exc.response["Error"]["Code"] != "NoSuchBucket":
                raise
            self.internal.create_bucket(Bucket=self.bucket)
        self.internal.put_bucket_cors(
            Bucket=self.bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedOrigins": get_settings().origins,
                        "AllowedMethods": ["GET", "HEAD", "PUT"],
                        "AllowedHeaders": ["*"],
                        "ExposeHeaders": ["ETag"],
                        "MaxAgeSeconds": 3600,
                    }
                ]
            },
        )

    # Multipart upload

    def start_upload(self, key: str, mime: str) -> str:
        res = self.internal.create_multipart_upload(Bucket=self.bucket, Key=key, ContentType=mime)
        return res["UploadId"]

    def part_url(self, key: str, upload_id: str, part_no: int) -> str:
        return self.public.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "UploadId": upload_id,
                "PartNumber": part_no,
            },
            ExpiresIn=URL_SECONDS,
        )

    def list_parts(self, key: str, upload_id: str) -> dict[int, dict[str, Any]]:
        parts: dict[int, dict[str, Any]] = {}
        marker = 0
        while True:
            res = self.internal.list_parts(
                Bucket=self.bucket, Key=key, UploadId=upload_id, PartNumberMarker=marker
            )
            page = res.get("Parts", [])
            parts.update({p["PartNumber"]: p for p in page})
            if not res.get("IsTruncated") or not page:
                return parts
            marker = page[-1]["PartNumber"]

    def finish_upload(self, key: str, upload_id: str, parts: dict[int, dict[str, Any]]) -> None:
        self.internal.complete_multipart_upload(
            Bucket=self.bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={
                "Parts": [{"PartNumber": n, "ETag": parts[n]["ETag"]} for n in sorted(parts)]
            },
        )

    def abort_upload(self, key: str, upload_id: str) -> None:
        try:
            self.internal.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=upload_id)
        except ClientError as exc:
            if not is_missing(exc):
                raise

    # Objects

    def size(self, key: str) -> int | None:
        try:
            return self.internal.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except ClientError as exc:
            if is_missing(exc):
                return None
            raise

    def stream(self, key: str, chunk: int = 4 * 1024 * 1024) -> Iterator[bytes]:
        body = self.internal.get_object(Bucket=self.bucket, Key=key)["Body"]
        try:
            yield from body.iter_chunks(chunk)
        finally:
            body.close()

    def put(self, key: str, data: bytes, mime: str) -> None:
        self.internal.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime)

    def delete(self, key: str) -> None:
        self.internal.delete_object(Bucket=self.bucket, Key=key)

    def url(self, key: str, *, public: bool = True) -> str:
        client = self.public if public else self.internal
        return client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=URL_SECONDS
        )


@lru_cache
def get_storage() -> Storage:
    return Storage()
