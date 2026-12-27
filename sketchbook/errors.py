class AppError(Exception):
    """An actionable, safe-to-display domain error."""

    def __init__(self, message: str, code: str = "invalid_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


class Conflict(AppError):
    def __init__(self, message: str = "This item changed. Reload before editing."):
        super().__init__(message, "revision_conflict", 409)


class UnknownOutcome(AppError):
    def __init__(self):
        super().__init__(
            "The provider may have received this request. No automatic retry was made. "
            "Reconcile its status before submitting another paid request.",
            "outcome_unknown", 409,
        )
