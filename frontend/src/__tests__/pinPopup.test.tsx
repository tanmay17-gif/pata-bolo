import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import PinPopup from '../pages/call/PinPopup';
import type { LivePin } from '../pages/call/types';

const PIN: LivePin = {
  lat: 19.0762, lng: 72.8776, radius_m: 22,
  digipin: '4FK5958828',
  confidence: 0.86,
  confirmed: true,
  placeName: 'Hari Sweets',
  relation: 'opposite',
};

describe('PinPopup', () => {
  it('renders name, relation, DIGIPIN 3-3-4 and confidence as text', () => {
    render(<PinPopup pin={PIN} alternatives={[]} onNotRight={vi.fn()} onPickAlternative={vi.fn()} />);
    expect(screen.getByText('Hari Sweets')).toBeTruthy();
    expect(screen.getByText('opposite')).toBeTruthy();
    const groups = Array.from(document.querySelectorAll('.pin-digipin-group')).map(g => g.textContent);
    expect(groups).toEqual(['4FK', '595', '8828']);
    expect(document.querySelector('.pin-conf-text')?.textContent).toContain('High 86%');
    expect(screen.getByText('Sent to driver')).toBeTruthy();
  });

  it('shows "—" when the server sent no confidence (never a default)', () => {
    render(<PinPopup pin={{ ...PIN, confidence: null }} alternatives={[]} onNotRight={vi.fn()} onPickAlternative={vi.fn()} />);
    expect(document.querySelector('.pin-conf-text')?.textContent).toContain('—');
    expect(document.querySelector('.pin-conf-bar')).toBeNull();
  });

  it('renders up to 3 alternative chips with distance and picks one', () => {
    const onPick = vi.fn();
    const alts = [
      { name: 'Hari Sweets Corner', lat: 1, lng: 2, distance_m: 120 },
      { name: 'Shri Hari Mithai', lat: 1, lng: 2, distance_m: 1500 },
      { name: 'Hari Bakery', lat: 1, lng: 2 },
      { name: 'Fourth', lat: 1, lng: 2 },
    ];
    render(<PinPopup pin={{ ...PIN, status: 'ambiguous' }} alternatives={alts} onNotRight={vi.fn()} onPickAlternative={onPick} />);
    const chips = document.querySelectorAll('.pin-alt-chip');
    expect(chips.length).toBe(3);
    expect(chips[0].textContent).toContain('120 m');
    expect(chips[1].textContent).toContain('1.5 km');
    fireEvent.click(screen.getByRole('button', { name: /Shri Hari Mithai/ }));
    expect(onPick).toHaveBeenCalledWith(alts[1]);
  });

  it('"Not right?" calls back and copy uses the grouped DIGIPIN', async () => {
    const onNotRight = vi.fn();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    render(<PinPopup pin={PIN} alternatives={[]} onNotRight={onNotRight} onPickAlternative={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Not right?' }));
    expect(onNotRight).toHaveBeenCalled();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Copy DIGIPIN' })); });
    expect(writeText).toHaveBeenCalledWith('4FK-595-8828');
  });
});
