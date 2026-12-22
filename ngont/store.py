"""One shared place for every working file, so any number of servers can run side by side.

NGONT_STORE=data                     a local folder (one server, or development)
NGONT_STORE=s3://my-bucket/ng-ont    a bucket (several servers). S3-compatible stores: set S3_ENDPOINT_URL.
NGONT_STORE=gs://my-bucket/ng-ont    Google Cloud Storage.

Servers keep nothing of their own. A write can say "only if nobody changed it since I read it"
(S3 If-Match / If-None-Match, or a Cloud Storage generation match), which is what makes two servers publishing at once safe without a database.

python -m ngont.store put mappings/claims.sssom.tsv mappings/claims.sssom.tsv
python -m ngont.store release-to release/       # copy the current release into a folder (for Git)
python -m ngont.store release-from release/     # restore: only into an empty store
"""
import fcntl
import hashlib
import os
import sys
import uuid
from functools import lru_cache
from pathlib import Path

from ngont.config import ROOT, settings

ANY = object()                  # write no matter what is there


class Conflict(Exception):
    """Someone else changed the object first."""


class FileStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise ValueError(f"key leaves the store: {key}")
        return p

    def get(self, key: str) -> tuple[bytes, str] | None:
        try:
            data = self._path(key).read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            return None
        return data, hashlib.sha256(data).hexdigest()

    def put(self, key: str, data: bytes, tag=ANY) -> None:
        """tag: ANY, None (must not exist yet), or the tag from get() (must be unchanged)."""
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        with (self.root / ".lock").open("w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            if tag is not ANY:
                now = self.get(key)
                if (now[1] if now else None) != tag:
                    raise Conflict(key)
            tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}")
            tmp.write_bytes(data)
            os.replace(tmp, p)

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def keys(self, prefix: str) -> list[str]:
        base = self.root.resolve()
        found = (p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file() and not p.name.startswith("."))
        return sorted(k for k in found if k.startswith(prefix))


class S3Store:
    def __init__(self, url: str):
        self.s3 = _s3()
        self.bucket, _, prefix = url.removeprefix("s3://").partition("/")
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""

    def get(self, key: str) -> tuple[bytes, str] | None:
        try:
            r = self.s3.get_object(Bucket=self.bucket, Key=self.prefix + key)
        except self.s3.exceptions.NoSuchKey:
            return None                                  # any other error (access, network) is raised, never "empty"
        return r["Body"].read(), r["ETag"]

    def put(self, key: str, data: bytes, tag=ANY) -> None:
        from botocore.exceptions import ClientError

        cond = {} if tag is ANY else {"IfNoneMatch": "*"} if tag is None else {"IfMatch": tag}
        try:
            self.s3.put_object(Bucket=self.bucket, Key=self.prefix + key, Body=data, **cond)
        except ClientError as e:
            if cond and e.response["ResponseMetadata"]["HTTPStatusCode"] in (404, 409, 412):
                raise Conflict(key) from e
            raise

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=self.prefix + key)

    def keys(self, prefix: str) -> list[str]:
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=self.prefix + prefix)
        return sorted(o["Key"].removeprefix(self.prefix) for p in pages for o in p.get("Contents", []))


class GCSStore:
    """The tag is the object's generation: Google recommends generations over ETags for preconditions."""

    def __init__(self, url: str, client=None):
        bucket, _, prefix = url.removeprefix("gs://").partition("/")
        self.bucket = (client or _gcs()).bucket(bucket)
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""

    def get(self, key: str) -> tuple[bytes, str] | None:
        from google.api_core.exceptions import NotFound

        for _ in range(5):
            blob = self.bucket.get_blob(self.prefix + key)      # None only for a missing object; other errors are raised
            if blob is None:
                return None
            try:                                                # pin the generation, so data and tag belong together
                return blob.download_as_bytes(if_generation_match=blob.generation), str(blob.generation)
            except NotFound:
                continue
            except Exception as e:
                if getattr(e, "code", None) != 412:
                    raise
        raise Conflict(key)

    def put(self, key: str, data: bytes, tag=ANY) -> None:
        from google.api_core.exceptions import NotFound, PreconditionFailed

        cond = {} if tag is ANY else {"if_generation_match": 0 if tag is None else int(tag)}
        try:
            self.bucket.blob(self.prefix + key).upload_from_string(data, content_type="application/octet-stream", **cond)
        except (PreconditionFailed, NotFound) as e:
            if cond:
                raise Conflict(key) from e
            raise

    def delete(self, key: str) -> None:
        from google.api_core.exceptions import NotFound

        try:
            self.bucket.blob(self.prefix + key).delete()
        except NotFound:
            pass

    def keys(self, prefix: str) -> list[str]:
        return sorted(b.name.removeprefix(self.prefix) for b in self.bucket.list_blobs(prefix=self.prefix + prefix))


@lru_cache(maxsize=1)
def _gcs():
    from google.cloud import storage

    return storage.Client()


@lru_cache(maxsize=1)
def _s3():
    import boto3

    return boto3.client("s3", endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None)


def shared():
    url = settings.store
    if url.startswith("gs://"):
        return GCSStore(url)
    return S3Store(url) if url.startswith("s3://") else FileStore(url)


def mapping(name: str) -> str:
    """Approved links: the shared copy if there is one, else the copy that came with this version of the app."""
    hit = shared().get(f"mappings/{name}")
    if hit:
        return hit[0].decode()
    if os.environ.get("NGONT_BUNDLED_MAPPINGS", "1") == "0":       # the control plane: only links approved there count
        return ""
    p = ROOT / "mappings" / name
    return p.read_text() if p.exists() else ""


def read_source(source: str) -> bytes:
    """A document or tree: s3://bucket/key, store:key (the shared store), or a local path."""
    if source.startswith("s3://"):
        bucket, _, key = source.removeprefix("s3://").partition("/")
        return _s3().get_object(Bucket=bucket, Key=key)["Body"].read()
    if source.startswith("gs://"):
        bucket, _, key = source.removeprefix("gs://").partition("/")
        return _gcs().bucket(bucket).blob(key).download_as_bytes()
    if source.startswith("store:"):
        hit = shared().get(source.removeprefix("store:"))
        if not hit:
            raise FileNotFoundError(source)
        return hit[0]
    return Path(source).read_bytes()


def main(cmd: str, *args: str) -> None:
    from ngont import release

    if cmd == "put":
        shared().put(args[1], Path(args[0]).read_bytes())
    elif cmd == "release-to":
        out = Path(args[0])
        for name in ("ontology.trig", "ontology.ttl"):
            data = release.current_file(name)
            if data is None:
                raise SystemExit("nothing published yet")
            out.mkdir(parents=True, exist_ok=True)
            (out / f".{name}").write_bytes(data)
            os.replace(out / f".{name}", out / name)
    elif cmd == "release-from":
        release.commit(release.open_store(Path(args[0])), None)          # None: refuse if a release is there already
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(*sys.argv[1:] or ["help"])
