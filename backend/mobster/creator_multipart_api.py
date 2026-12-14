"""Authenticated creator multipart HTTP boundary."""
import re

from .creator_cloud_onboarding import CloudConsentError
from .creator_multipart_service import MultipartConflict, MultipartUnavailable

ROOT = "/me/storage/uploads"
_SESSION = re.compile(r"^/me/storage/uploads/([0-9a-fA-F-]{36})(?:/(part|chunk|complete|abort|publish))?$")


def matches(path):
    return path == ROOT or _SESSION.fullmatch(path) is not None


def dispatch(api, environ, start_response, request_id):
    path = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "GET").upper()
    match = _SESSION.fullmatch(path)
    action = match.group(2) if match else None

    def problem(status, code, title):
        return api._response(start_response, status,
            api._problem(request_id, int(status[:3]), code, title))

    if method != ("GET" if match and action is None else "POST"):
        return problem("405 Method Not Allowed", "method_not_allowed", "Method not allowed")
    try:
        owner = api._account_id(environ)
        if not owner:
            raise PermissionError("sign-in required")
        if environ.get("QUERY_STRING"):
            raise CloudConsentError("unexpected query")
        service = getattr(api, "creator_multipart_service", None)
        if service is None:
            return problem("503 Service Unavailable", "creator_storage_unavailable",
                "Creator storage uploads are not available")
        if path == ROOT:
            result = service.create(owner, api._read_json(environ))
        elif action == "chunk":
            from .terabox_transfer import relay_part
            result = relay_part(service, owner, match.group(1), environ)
        elif action is None:
            result = service.status(owner, match.group(1))
        else:
            payload = api._read_json(environ)
            if action == "part":
                if set(payload) != {"partNumber"} or type(payload["partNumber"]) is not int:
                    raise CloudConsentError("invalid part request")
                result = service.part(owner, match.group(1), payload["partNumber"])
            elif action == "publish":
                from .creator_catalogue_delivery import CreatorCatalogueDelivery
                publisher = getattr(api,"creator_publication_service",None)
                delivery = getattr(api,"media_delivery",None)
                if (publisher is None or publisher.multipart is not service
                        or not isinstance(delivery,CreatorCatalogueDelivery)
                        or delivery.multipart is not service):
                    return problem("503 Service Unavailable","creator_publication_unavailable",
                                   "Creator publication is not available")
                result = publisher.publish(owner,match.group(1),payload)
            else:
                if payload != {}:
                    raise CloudConsentError("unexpected request fields")
                result = service.finish(owner, match.group(1), abort=action == "abort")
        return api._response(start_response, "200 OK", result)
    except PermissionError:
        return problem("401 Unauthorized", "unauthorized", "Sign-in required")
    except MultipartConflict:
        return problem("409 Conflict", "multipart_conflict", "Upload state requires attention")
    except MultipartUnavailable:
        return problem("503 Service Unavailable", "creator_storage_unavailable", "Creator storage unavailable")
    except (CloudConsentError, ValueError, TypeError):
        return problem("400 Bad Request", "invalid_multipart_request", "Upload request unavailable")
    except Exception:
        return problem("503 Service Unavailable", "creator_storage_unavailable", "Creator storage unavailable")
