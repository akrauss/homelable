"""Read the FortiOS device inventory over HTTPS."""

import re
import ssl
from contextlib import suppress
from ipaddress import IPv4Address
from typing import Any

import httpx
from httpx import AsyncClient

from app.schemas.fortigate import FortigateAsset
from app.services.mac_utils import normalize_mac

_MAC_PATTERN = re.compile(r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}")


def _string(record: dict[str, Any], key: str) -> str | None:
    value = record.get(key)
    return (value.strip() or None) if isinstance(value, str) else None


def _positive_int(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _asset(record: dict[str, Any]) -> FortigateAsset | None:
    mac = normalize_mac(_string(record, "mac"))
    if not mac or not _MAC_PATTERN.fullmatch(mac) or mac in {"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"}:
        return None

    raw_ip = _string(record, "ipv4_address")
    ip = None
    if raw_ip and raw_ip != "0.0.0.0":
        with suppress(ValueError):
            ip = str(IPv4Address(raw_ip))

    online = record.get("is_online")
    return FortigateAsset(
        mac=mac,
        ip=ip,
        hostname=_string(record, "hostname"),
        vendor=_string(record, "hardware_vendor"),
        os=_string(record, "os_name"),
        interface=_string(record, "detected_interface"),
        vlan=_positive_int(record.get("fortiswitch_vlan_id")),
        switch_port=_string(record, "fortiswitch_port_name"),
        ssid=_string(record, "fortiap_ssid"),
        last_seen=_positive_int(record.get("last_seen")),
        online=online if isinstance(online, bool) else None,
    )


async def fetch_fortigate_assets(
    url: str, token: str, vdom: str, ca_bundle: str
) -> tuple[list[FortigateAsset], int]:
    try:
        origin = httpx.URL(url)
        if (
            origin.scheme != "https"
            or not origin.host
            or origin.userinfo
            or origin.path != "/"
            or origin.query
            or origin.fragment
        ):
            raise ValueError
    except (ValueError, httpx.InvalidURL) as exc:
        raise ValueError("FORTIGATE_URL must be an HTTPS origin, with an optional port.") from exc

    try:
        verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=ca_bundle) if ca_bundle else True
    except OSError as exc:
        raise ValueError("Could not load FORTIGATE_CA_BUNDLE.") from exc

    try:
        async with AsyncClient(verify=verify, trust_env=False, follow_redirects=False, timeout=15.0) as client:
            response = await client.get(
                origin.copy_with(path="/api/v2/monitor/user/device/query"),
                params={"vdom": vdom},
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise ConnectionError(f"FortiGate returned HTTP {exc.response.status_code}.") from exc
    except httpx.RequestError as exc:
        raise ConnectionError("Could not reach FortiGate over HTTPS. Check connectivity and TLS trust.") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise ConnectionError("FortiGate returned invalid JSON.") from exc

    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise ConnectionError("FortiGate did not return a successful inventory response.")
    records = payload.get("results")
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ConnectionError("FortiGate returned an invalid inventory list.")
    total = payload.get("total")
    if isinstance(total, int) and total > len(records):
        raise ConnectionError("FortiGate returned only part of its inventory.")

    assets = [asset for record in records if (asset := _asset(record)) is not None]
    return assets, len(records) - len(assets)
