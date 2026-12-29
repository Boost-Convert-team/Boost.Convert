import hashlib
import hmac
from ipaddress import ip_address, ip_network

from flask import current_app, request

IPV6_HOME_PREFIX = 64


def get_network_key() -> str | None:
    network = read_network(request.remote_addr)

    if network is None:
        return None

    secret = str(current_app.secret_key).encode("utf-8")

    return hmac.new(secret, f"network:{network}".encode("utf-8"), hashlib.sha256).hexdigest()


def read_network(remote_address: str | None) -> str | None:
    try:
        address = ip_address(remote_address or "")
    except ValueError:
        return None

    if address.version == 6:
        return str(ip_network((address, IPV6_HOME_PREFIX), strict=False))

    return str(address)
