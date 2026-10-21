import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import App from './App';

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe('App shell', () => {
  it('shows the meetings page at the root', () => {
    renderAt('/');
    expect(screen.getByRole('heading', { name: 'Meetings' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'MeetTrace' })).toHaveAttribute('href', '/');
  });

  it('restores a meeting page from its URL', () => {
    renderAt('/meetings/mtg_123');
    expect(screen.getByRole('heading', { name: 'Meeting mtg_123' })).toBeInTheDocument();
  });

  it('shows a not-found page for unknown routes', () => {
    renderAt('/nowhere');
    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
  });
});
