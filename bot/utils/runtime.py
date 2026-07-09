import os


def is_vercel() -> bool:
    """Return True jika bot sedang run dalam persekitaran Vercel serverless."""
    return os.getenv("VERCEL") == "1" or bool(os.getenv("VERCEL_URL"))
