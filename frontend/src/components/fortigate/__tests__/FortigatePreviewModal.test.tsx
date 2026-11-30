import { fireEvent, render, screen, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fortigateApi, type FortigatePreview, type FortigatePreviewEntry } from '@/api/client'
import { FortigatePreviewModal } from '../FortigatePreviewModal'

vi.mock('@/api/client', () => ({ fortigateApi: { preview: vi.fn() } }))

const asset: FortigatePreviewEntry = {
  mac: 'bc:24:11:00:00:01',
  ip: '192.0.2.1',
  hostname: 'Test device',
  vendor: null,
  os: null,
  interface: 'clients',
  vlan: 11,
  switch_port: 'port12',
  ssid: null,
  last_seen: null,
  online: true,
  status: 'new',
  inventory_id: null,
  inventory_name: null,
  conflicts: [],
}

describe('FortiGate inventory preview', () => {
  beforeEach(() => vi.resetAllMocks())

  it('loads the preview on demand and shows MAC matches and conflicts', async () => {
    vi.mocked(fortigateApi.preview).mockResolvedValue({
      data: {
        skipped: 1,
        entries: [
          { ...asset, status: 'matched', inventory_id: 'known', inventory_name: 'Saved device' },
          {
            ...asset,
            mac: 'bc:24:11:00:00:02',
            hostname: 'Address conflict',
            status: 'conflict',
            conflicts: ['inventory_ip'],
          },
        ],
      },
    } as AxiosResponse<FortigatePreview>)
    render(<FortigatePreviewModal onClose={vi.fn()} />)
    expect(fortigateApi.preview).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Load Preview' }))
    const table = await screen.findByRole('table')
    expect(screen.getByRole('status')).toHaveTextContent('0 new · 1 matched · 1 conflicts · 1 skipped')
    expect(within(table).getByText('Saved device')).toBeInTheDocument()
    expect(within(table).getByText('IP is listed on another inventory entry')).toBeInTheDocument()
    expect(within(table).getAllByRole('row')[1]).toHaveTextContent('Address conflict')
  })

  it('shows the backend configuration error and allows retrying', async () => {
    const response = { data: { detail: 'Configure FORTIGATE_URL.' } } as AxiosResponse
    vi.mocked(fortigateApi.preview).mockRejectedValue(new AxiosError(undefined, undefined, undefined, undefined, response))
    render(<FortigatePreviewModal onClose={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'Load Preview' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Configure FORTIGATE_URL.')
    expect(screen.getByRole('button', { name: 'Load Preview' })).toBeEnabled()
  })
})
