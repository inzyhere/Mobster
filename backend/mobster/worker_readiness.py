"""Read-only worker dependency checks. Never claim or change a job."""
from .migrations import migration_status


def check_worker_dependencies(connection, storage):
    schema = migration_status(connection)["ready"]
    bucket = False
    if storage is not None:
        try:
            storage.client.head_bucket(Bucket=storage.bucket)
            bucket = True
        except Exception:
            pass
    return {"ready": schema and bucket, "schema": schema, "bucketReachable": bucket,
            "writePermissionsVerified": False}


def tools_ready(scanner, extractor):
    for adapter in (scanner, extractor):
        if adapter is None:
            return False
        check = getattr(adapter, "preflight", None)
        # Existing custom adapters may not implement preflight. Their actual
        # per-job evidence remains mandatory; this is not proof of scan quality.
        if callable(check):
            try:
                if check() is not True:
                    return False
            except Exception:
                return False
    return True
