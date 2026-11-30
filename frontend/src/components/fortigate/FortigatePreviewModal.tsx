import { useState } from 'react'
import { isAxiosError } from 'axios'
import { fortigateApi, type FortigatePreview, type FortigatePreviewEntry } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'

const statusLabels = {
  new: 'New',
  matched: 'Matched by MAC',
  conflict: 'Conflict',
}

const conflictLabels = {
  source_mac: 'MAC appears more than once on FortiGate',
  inventory_mac: 'MAC matches multiple inventory entries',
  source_ip: 'IP belongs to multiple FortiGate MACs',
  inventory_ip: 'IP is listed on another inventory entry',
}

const statusOrder = { conflict: 0, matched: 1, new: 2 }

function AssetRow({ entry }: { entry: FortigatePreviewEntry }) {
  const hardware = [entry.vendor, entry.os].filter(Boolean).join(' · ')
  const network = [
    entry.interface,
    entry.vlan && `VLAN ${entry.vlan}`,
    entry.switch_port && `Port ${entry.switch_port}`,
    entry.ssid,
  ].filter(Boolean).join(' · ')
  return (
    <tr className="border-t border-border align-top">
      <td className="p-2">
        <div>{entry.hostname || entry.mac}</div>
        {hardware && <div className="text-muted-foreground">{hardware}</div>}
      </td>
      <td className="p-2 font-mono whitespace-nowrap">
        <div>{entry.ip || '—'}</div>
        <div className="text-muted-foreground">{entry.mac}</div>
      </td>
      <td className="p-2">
        <div>{network || '—'}</div>
        <div className="text-muted-foreground">
          {entry.online === true ? 'Online' : entry.online === false ? 'Offline' : 'Status unknown'}
          {entry.last_seen && ` · ${new Date(entry.last_seen * 1000).toLocaleString()}`}
        </div>
      </td>
      <td className="p-2">
        <div className={entry.status === 'conflict' ? 'text-amber-500' : undefined}>
          {statusLabels[entry.status]}
        </div>
        {entry.inventory_name && <div>{entry.inventory_name}</div>}
        {entry.conflicts.map((reason) => (
          <div className="text-muted-foreground" key={reason}>{conflictLabels[reason]}</div>
        ))}
      </td>
    </tr>
  )
}

export function FortigatePreviewModal({ onClose }: { onClose: () => void }) {
  const [preview, setPreview] = useState<FortigatePreview | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const entries = preview?.entries ?? []
  const counts = { new: 0, matched: 0, conflict: 0 }
  for (const entry of entries) counts[entry.status] += 1
  const sortedEntries = [...entries].sort((a, b) => statusOrder[a.status] - statusOrder[b.status])

  async function loadPreview() {
    setLoading(true)
    setError('')
    setPreview(null)
    try {
      const result = await fortigateApi.preview()
      setPreview(result.data)
    } catch (e) {
      const detail = isAxiosError<{ detail?: string }>(e) ? e.response?.data?.detail : undefined
      setError(detail || 'Could not load the FortiGate inventory.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="bg-popover border-border max-h-[85vh] flex flex-col sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>FortiGate Import Preview</DialogTitle>
          <DialogDescription>Compare the FortiGate device list with your Device Inventory.</DialogDescription>
        </DialogHeader>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        {preview && (
          <>
            <p role="status" className="text-sm text-muted-foreground">
              {counts.new} new · {counts.matched} matched · {counts.conflict} conflicts · {preview.skipped} skipped
            </p>
            {entries.length === 0 && <p className="text-sm">No assets with a valid MAC address were returned.</p>}
            {entries.length > 0 && (
              <div className="min-h-0 overflow-auto rounded-md border border-border">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-popover">
                    <tr>
                      <th scope="col" className="p-2">Device</th>
                      <th scope="col" className="p-2">Addresses</th>
                      <th scope="col" className="p-2">Connection</th>
                      <th scope="col" className="p-2">Inventory match</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedEntries.map((entry, index) => (
                      <AssetRow key={`${entry.mac}-${index}`} entry={entry} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Close</Button>
          <Button onClick={() => void loadPreview()} disabled={loading}>
            {loading ? 'Loading…' : preview ? 'Refresh Preview' : 'Load Preview'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
