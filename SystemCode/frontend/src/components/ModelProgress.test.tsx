import { act, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import ModelProgress from './ModelProgress';
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });
it('polls measured bytes through verification and runtime loading until ready', async () => {
  vi.useFakeTimers();
  const poll = vi.spyOn(api, 'modelStatus')
    .mockResolvedValueOnce({ state: 'downloading', downloaded_bytes: 25, total_bytes: 100 })
    .mockResolvedValueOnce({ state: 'verifying', downloaded_bytes: 100, total_bytes: 100 })
    .mockResolvedValueOnce({ state: 'loading', downloaded_bytes: 100, total_bytes: 100 })
    .mockResolvedValue({ state: 'ready', downloaded_bytes: 100, total_bytes: 100 });
  render(<ModelProgress />);
  await act(async () => {});
  expect(screen.getByRole('progressbar', { name: 'Speech model download' })).toHaveAttribute('value', '25');
  expect(screen.getByText(/25% downloaded/)).toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(screen.getByText(/Verifying speech models/)).toBeInTheDocument();
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(screen.getByText(/Loading and checking/)).toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(screen.getByText(/Speech models are ready/)).toBeInTheDocument();
  expect(poll).toHaveBeenCalledTimes(4);
});
it('reports preparation failure without claiming completion', async () => {
  vi.spyOn(api, 'modelStatus').mockResolvedValue({ state: 'failed', downloaded_bytes: 9, total_bytes: 100 });
  render(<ModelProgress />);
  expect(await screen.findByText(/Model preparation failed/)).toBeInTheDocument();
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
});
