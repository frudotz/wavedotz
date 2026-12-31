"""API'nin HTTP koduna çevirdiği hatalar. Mesajlar kullanıcıya gösterilir."""


class WavedotzError(Exception):
    status = 500
    code = "internal"


class NotFound(WavedotzError):
    status, code = 404, "not_found"


class Forbidden(WavedotzError):
    status, code = 403, "forbidden"


class StaleRevision(WavedotzError):
    status, code = 409, "stale_revision"


class Conflict(WavedotzError):
    status, code = 409, "conflict"


class ConfigChanged(WavedotzError):
    status, code = 409, "config_changed"


class Invalid(WavedotzError):
    status, code = 422, "invalid"


class Unavailable(WavedotzError):
    status, code = 503, "unavailable"
