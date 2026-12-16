"""drf-spectacular hooks for PDN."""


def filter_v1_endpoints(endpoints):
    """Publish only canonical /api/v1/ paths (omit one-release unversioned aliases)."""
    return [e for e in endpoints if e[0].startswith("/api/v1/")]
