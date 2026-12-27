"""Which certificates to believe when connecting to a service on the internet."""

import functools
import ssl

import certifi


@functools.cache
def trusted() -> ssl.SSLContext:
    """Windows' own list and the usual one of browsers. Windows adds many only when one of its own programs first needs them, and Python isn't one."""
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context
