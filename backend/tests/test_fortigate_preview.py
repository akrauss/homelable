from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import InventoryDevice
from app.services import fortigate_service

PREVIEW = "/api/v1/fortigate/preview"


@pytest.fixture
def fortigate_transport(monkeypatch: pytest.MonkeyPatch) -> Callable[[Any], None]:
    monkeypatch.setattr(settings, "fortigate_url", "https://fortigate.test:8443")
    monkeypatch.setattr(settings, "fortigate_api_token", SecretStr("test-fortigate-key"))
    monkeypatch.setattr(settings, "fortigate_vdom", "lab")
    monkeypatch.setattr(settings, "fortigate_ca_bundle", "")

    def use(handler: Any) -> None:
        def mock_client(**kwargs: Any) -> httpx.AsyncClient:
            assert kwargs["verify"] is True
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr(fortigate_service, "AsyncClient", mock_client)

    return use


async def test_preview_requires_authentication(client: httpx.AsyncClient) -> None:
    assert (await client.get(PREVIEW)).status_code == 401


async def test_preview_reports_missing_configuration(
    client: httpx.AsyncClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "fortigate_url", "")
    response = await client.get(PREVIEW, headers=headers)
    assert response.status_code == 503
    assert "FORTIGATE_URL" in response.json()["detail"]


async def test_preview_matches_mac_and_reports_address_conflicts_without_writing(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    db_session: AsyncSession,
    fortigate_transport: Callable[[Any], None],
) -> None:
    matched = InventoryDevice(
        mac="BC-24-11-00-00-01", ip="192.0.2.10", label="Curated name", status="hidden"
    )
    reused_address = InventoryDevice(mac="bc:24:11:00:00:09", ip="192.0.2.14, 192.0.2.20")
    db_session.add_all([matched, reused_address])
    await db_session.commit()
    records = [
        {
            "mac": "bc:24:11:0:0:1",
            "ipv4_address": "192.0.2.11",
            "hostname": "Observed name",
            "fortiswitch_vlan_id": 11,
            "fortiswitch_port_name": "port12",
            "fortiap_ssid": "Home",
            "last_seen": 1721681857,
            "is_online": True,
        },
        {"mac": "bc:24:11:00:00:02"},
        {"mac": "bc:24:11:00:00:03", "ipv4_address": "192.0.2.20"},
        {"mac": "bc:24:11:00:00:04", "ipv4_address": "192.0.2.20"},
        {"mac": "invalid"},
    ]

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "https://fortigate.test:8443/api/v2/monitor/user/device/query?vdom=lab"
        assert request.headers["Authorization"] == "Bearer test-fortigate-key"
        return httpx.Response(200, json={"status": "success", "results": records, "total": len(records)})

    fortigate_transport(reply)
    response = await client.get(PREVIEW, headers=headers)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert "test-fortigate-key" not in response.text

    result = response.json()
    assert result["skipped"] == 1
    found, new, *conflicts = result["entries"]
    assert found["status"] == "matched"
    assert found["inventory_id"] == matched.id
    assert found["inventory_name"] == "Curated name"
    assert found["vlan"] == 11
    assert found["switch_port"] == "port12"
    assert found["ssid"] == "Home"
    assert found["online"] is True
    assert new["status"] == "new"
    assert new["ip"] is None
    assert new["online"] is None
    for conflict in conflicts:
        assert conflict["status"] == "conflict"
        assert conflict["inventory_id"] is None
        assert conflict["conflicts"] == ["source_ip", "inventory_ip"]

    await db_session.refresh(matched)
    assert matched.status == "hidden"
    assert matched.ip == "192.0.2.10"
    assert matched.label == "Curated name"
    assert len((await db_session.scalars(select(InventoryDevice))).all()) == 2


async def test_preview_reports_ambiguous_macs(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    db_session: AsyncSession,
    fortigate_transport: Callable[[Any], None],
) -> None:
    mac = "bc:24:11:00:00:01"
    db_session.add_all([InventoryDevice(mac=mac), InventoryDevice(mac=mac)])
    await db_session.commit()
    records = [{"mac": mac, "ipv4_address": f"192.0.2.{i}"} for i in [1, 2]]
    fortigate_transport(lambda _: httpx.Response(200, json={"status": "success", "results": records}))

    response = await client.get(PREVIEW, headers=headers)
    assert response.status_code == 200
    for entry in response.json()["entries"]:
        assert entry["status"] == "conflict"
        assert entry["inventory_id"] is None
        assert entry["conflicts"] == ["source_mac", "inventory_mac"]


@pytest.mark.parametrize(
    ("upstream", "detail"),
    [
        (httpx.Response(403, text="sensitive data"), "FortiGate returned HTTP 403."),
        (httpx.Response(302, headers={"Location": "https://elsewhere.test"}), "FortiGate returned HTTP 302."),
        (
            httpx.Response(200, json={"status": "success", "results": [], "total": 3}),
            "FortiGate returned only part of its inventory.",
        ),
    ],
)
async def test_preview_rejects_upstream_failures(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    fortigate_transport: Callable[[Any], None],
    upstream: httpx.Response,
    detail: str,
) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "fortigate.test"
        return upstream

    fortigate_transport(reply)
    response = await client.get(PREVIEW, headers=headers)
    assert response.status_code == 502
    assert response.json() == {"detail": detail}
