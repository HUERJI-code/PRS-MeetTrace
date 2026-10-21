import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import App from './App';
import { V, health, json, route, status } from './test/fixtures';

function renderAt(path: string) {
  route({
    '/health': () => json(health(true)),
    '/meetings': () => json({ ...V, items: [], total: 0, offset: 0, limit: 20 }),
    '/status': () => json(status('mtg_123', { stage: 'audio', status: 'processing' })),
  });
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe('App shell', () => {
  it('shows the meetings page at the root', async () => {
    renderAt('/');
    expect(screen.getByRole('heading', { name: 'Meetings' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'MeetTrace' })).toHaveAttribute('href', '/');
    expect(await screen.findByText('No meetings yet')).toBeInTheDocument();
  });

  it('restores a meeting page from its URL', async () => {
    renderAt('/meetings/mtg_123');
    expect(await screen.findByText('mtg_123')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Processing' })).toBeInTheDocument();
  });

  it('shows a not-found page for unknown routes', () => {
    renderAt('/nowhere');
    expect(screen.getByText('Page not found')).toBeInTheDocument();
  });
});
