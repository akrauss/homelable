from typing import Literal

from pydantic import BaseModel

FortigateConflict = Literal["source_mac", "inventory_mac", "source_ip", "inventory_ip"]


class FortigateAsset(BaseModel):
    mac: str
    ip: str | None
    hostname: str | None
    vendor: str | None
    os: str | None
    interface: str | None
    vlan: int | None
    switch_port: str | None
    ssid: str | None
    last_seen: int | None
    online: bool | None


class FortigatePreviewEntry(FortigateAsset):
    status: Literal["new", "matched", "conflict"]
    inventory_id: str | None
    inventory_name: str | None
    conflicts: list[FortigateConflict]


class FortigatePreview(BaseModel):
    entries: list[FortigatePreviewEntry]
    skipped: int
