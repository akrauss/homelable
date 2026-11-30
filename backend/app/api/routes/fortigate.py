"""Read-only comparison of FortiGate assets with the Device Inventory."""

from collections import Counter, defaultdict

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.database import get_db
from app.db.models import InventoryDevice
from app.schemas.fortigate import FortigateConflict, FortigatePreview, FortigatePreviewEntry
from app.services.fortigate_service import fetch_fortigate_assets
from app.services.inventory_sync import ip_tokens
from app.services.mac_utils import normalize_mac

router = APIRouter()


@router.get("/preview", response_model=FortigatePreview)
async def preview_fortigate(
    response: Response,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(get_current_user),
) -> FortigatePreview:
    url = settings.fortigate_url.strip()
    token = settings.fortigate_api_token.get_secret_value().strip()
    if not url or not token:
        raise HTTPException(503, "Configure FORTIGATE_URL and FORTIGATE_API_TOKEN on the backend.")

    try:
        assets, skipped = await fetch_fortigate_assets(
            url, token, settings.fortigate_vdom.strip() or "root", settings.fortigate_ca_bundle
        )
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ConnectionError as exc:
        raise HTTPException(502, str(exc)) from exc

    response.headers["Cache-Control"] = "no-store"
    devices = (await db.scalars(select(InventoryDevice))).all()
    by_mac: dict[str, list[InventoryDevice]] = defaultdict(list)
    by_ip: dict[str, list[InventoryDevice]] = defaultdict(list)
    for device in devices:
        if mac := normalize_mac(device.mac):
            by_mac[mac].append(device)
        for ip in set(ip_tokens(device.ip)):
            by_ip[ip].append(device)

    source_macs = Counter(asset.mac for asset in assets)
    source_ips: dict[str, set[str]] = defaultdict(set)
    for asset in assets:
        if asset.ip:
            source_ips[asset.ip].add(asset.mac)

    entries = []
    for asset in assets:
        matches = by_mac.get(asset.mac, [])
        match = matches[0] if len(matches) == 1 else None
        conflicts: list[FortigateConflict] = []
        if source_macs[asset.mac] > 1:
            conflicts.append("source_mac")
        if len(matches) > 1:
            conflicts.append("inventory_mac")
        if asset.ip and len(source_ips[asset.ip]) > 1:
            conflicts.append("source_ip")
        if asset.ip and any(normalize_mac(device.mac) != asset.mac for device in by_ip.get(asset.ip, [])):
            conflicts.append("inventory_ip")

        entries.append(FortigatePreviewEntry(
            **asset.model_dump(),
            status="conflict" if conflicts else "matched" if match else "new",
            inventory_id=match.id if match else None,
            inventory_name=(match.label or match.friendly_name or match.hostname) if match else None,
            conflicts=conflicts,
        ))

    return FortigatePreview(entries=entries, skipped=skipped)
