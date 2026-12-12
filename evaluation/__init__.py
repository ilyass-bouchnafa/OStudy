import re


def said(error: Exception, limit: int = 600) -> str:
    """A provider's message for a report, without the identifier of the account it names."""
    return re.sub(r"\b(org|proj|user)_[A-Za-z0-9]{6,}", r"\1_…", str(error))[:limit]
