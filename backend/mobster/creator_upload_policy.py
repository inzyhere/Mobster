"""Advisory creator upload choices; no provider writes or client-supplied evidence."""
from .creator_cloud_onboarding import effective_upload_limit
from .upload_policy import processing_limit
from .worker_readiness import tools_ready
from .creator_catalogue_delivery import CreatorCatalogueDelivery


def creator_upload_options(api, owner):
    service = getattr(api,"creator_multipart_service",None)
    publisher = getattr(api,"creator_publication_service",None)
    delivery = getattr(api,"media_delivery",None)
    if (service is None or publisher is None or publisher.multipart is not service
            or not isinstance(delivery,CreatorCatalogueDelivery) or delivery.multipart is not service
            or not (publisher.verification_ready() if callable(getattr(publisher,"verification_ready",None))
                    else tools_ready(publisher.scanner,publisher.extractor))):
        return []
    choices = []
    for row in service.store.list_connections(owner)[:10]:
        if row.get("state")!="authorized" or row.get("provider")!="backblaze_b2":
            continue
        try:
            connection_id = row["connectionId"]
            provider,subject,credentials = service.store.read_authorization(owner,connection_id)
            evidence = service._verified(owner,connection_id,provider,subject)
            service._transfer(owner,connection_id,provider,subject,
                              credentials["bucket_name"],credentials["bucket_id"])
            with service.connect() as db, db.cursor() as cur:
                cur.execute("""SELECT COALESCE(sum(size_bytes),0) FROM mobster_creator_storage_reservation
                    WHERE provider=%s AND provider_subject=%s AND released_at IS NULL""",(provider,subject))
                held = int(cur.fetchone()[0])
            limit = effective_upload_limit(available_bytes=evidence.available_bytes,reserved_bytes=held,
                file_limit=evidence.provider_file_limit,processing_limit=min(evidence.processing_limit,processing_limit()),
                platform_limit=evidence.platform_limit,delivery_verified=evidence.delivery_verified,
                spending_control_verified=evidence.spending_control_verified)
            # Include zero-capacity authorized connections for existing recovery, not new uploads.
            choices.append({"connectionId":connection_id,"provider":provider,"maxUploadBytes":limit})
        except Exception:
            continue
    return choices
