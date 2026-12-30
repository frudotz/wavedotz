"""API'nin HTTP koduna çevirdiği hatalar. Mesajlar kullanıcıya gösterilir."""


class AuralithError(Exception):
    status = 500
    code = "internal"


class NotFound(AuralithError):
    status, code = 404, "not_found"


class Forbidden(AuralithError):
    status, code = 403, "forbidden"


class StaleRevision(AuralithError):
    status, code = 409, "stale_revision"


class Conflict(AuralithError):
    status, code = 409, "conflict"


class ConfigChanged(AuralithError):
    status, code = 409, "config_changed"


class Invalid(AuralithError):
    status, code = 422, "invalid"


class Unavailable(AuralithError):
    status, code = 503, "unavailable"
