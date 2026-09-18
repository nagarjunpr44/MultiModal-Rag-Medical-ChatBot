"""The shared rate limiter.

Lives in its own module because routes and app startup both need it, and importing app.main from a
route would be circular.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
