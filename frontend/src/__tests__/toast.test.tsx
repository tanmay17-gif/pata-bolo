/**
 * Driver location toast & map sheet unit + component tests.
 */
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CallPage, { DriverToast, MapSheet, type DriverToastData } from '../pages/Call';
import { api } from '../api';

vi.mock('../map', () => ({
  default: function MockMapView(props: any) {
    return (
      <div
        data-testid="mock-map"
        data-lat={props.pin?.lat}
        data-lng={props.pin?.lng}
      />
    );
  },
}));

vi.mock('../voice/tts', () => ({
  speak: (_text: string, _lang: string, onEnd?: () => void) => {
    onEnd?.();
  },
  getLastTtsLatencyMs: () => 0,
}));

const SAMPLE_TOAST: DriverToastData = {
  id: 'test-location-1',
  kind: 'resolved',
  title: "Customer Asha's location",
  body: 'Opposite Don Bosco basketball court',
  distance_m: 320,
  lat: 19.025321,
  lng: 72.857667,
  radius_m: 45,
  digipin: '4P3-JK7-9M2Q',
  confidence: 0.88,
  link: '/d/4P3-JK7-9M2Q',
};

describe('Driver location toast & map sheet', () => {
  beforeEach(() => {
    vi.stubGlobal('matchMedia', vi.fn().mockImplementation((q: string) => ({
      matches: false,
      media: q,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })));
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders DriverToast with role="status" and opens MapSheet on tap with exact coordinates & Google Maps link', () => {
    const onOpen = vi.fn();
    const onDismiss = vi.fn();
    const { rerender } = render(
      <DriverToast toast={SAMPLE_TOAST} onOpen={onOpen} onDismiss={onDismiss} />
    );

    const statusEl = screen.getByRole('status');
    expect(statusEl.textContent).toContain("Customer Asha's location");
    expect(statusEl.textContent).toContain('Opposite Don Bosco basketball court');
    fireEvent.click(statusEl);
    expect(onOpen).toHaveBeenCalledTimes(1);

    rerender(
      <MapSheet
        toast={SAMPLE_TOAST}
        pin={{
          digipin: '4P3-JK7-9M2Q',
          confidence: 0.88,
          confirmed: true,
          lat: 19.025321,
          lng: 72.857667,
          radius_m: 45,
        }}
        driverPos={{ lat: 19.022, lng: 72.855 }}
        driverLang="en"
        onClose={vi.fn()}
        onUtterance={vi.fn().mockResolvedValue(undefined)}
      />
    );

    const map = screen.getByTestId('mock-map');
    expect(map.getAttribute('data-lat')).toBe('19.025321');
    expect(map.getAttribute('data-lng')).toBe('72.857667');

    const mapsLink = screen.getByRole('link', { name: /Open in Maps/i });
    expect(mapsLink.getAttribute('href')).toBe(
      'https://www.google.com/maps/search/?api=1&query=19.025321,72.857667'
    );
  });

  it('auto-follow flips to Driver face before showing toast, and toast is never rendered inside Customer face', async () => {
    vi.spyOn(api, 'createCall').mockResolvedValue({
      call_id: 'test-call-1',
      customer_lang: 'hi',
      driver_lang: 'en',
    });
    vi.spyOn(api, 'callUtterance').mockResolvedValue({
      call_id: 'test-call-1',
      intent: 'LOCATE_CUSTOMER',
      entities: {},
      status: 'ok',
      pin: { lat: 19.025321, lng: 72.857667, radius_m: 45 },
      digipin: '4P3JK79M2Q',
      confidence: 0.9,
      candidates: [],
      constraints: [],
      actions: [
        {
          to: 'customer',
          kind: 'show',
          text: 'Pin confirmed and sent to the driver.',
          lang: 'hi',
          payload: {
            pin: { lat: 19.025321, lng: 72.857667, radius_m: 45 },
            digipin: '4P3JK79M2Q',
            confidence: 0.9,
          },
        },
        {
          to: 'driver',
          kind: 'notify',
          text: 'Opposite Don Bosco basketball court',
          lang: 'en',
          payload: { ...SAMPLE_TOAST, digipin: '4P3JK79M2Q' },
        },
      ],
      trace: [],
    });

    const { container } = render(
      <MemoryRouter>
        <CallPage />
      </MemoryRouter>
    );

    // Trigger customer utterance via example phrase button
    const exBtn = screen.getByText(/Near a bank and behind a temple/i);
    await act(async () => {
      fireEvent.click(exBtn);
    });

    await waitFor(() => {
      const driverTab = screen.getByRole('tab', { name: 'Driver' });
      expect(driverTab.getAttribute('aria-selected')).toBe('true');
    });

    // Toast must be inside .call-face-driver, NEVER inside .call-face-customer
    const customerFace = container.querySelector('.call-face-customer');
    const driverFace = container.querySelector('.call-face-driver');
    expect(customerFace?.querySelector('.driver-toast')).toBeNull();
    expect(driverFace?.querySelector('.driver-toast')).not.toBeNull();

    // Tap the toast to open the full-screen MapSheet
    const toastEl = driverFace!.querySelector('.driver-toast')!;
    fireEvent.click(toastEl);

    const dialog = screen.getByRole('dialog');
    expect(dialog.textContent).toContain("Customer Asha's location");
    const mapsLink = screen.getByRole('link', { name: /Maps/i });
    expect(mapsLink.getAttribute('href')).toBe(
      'https://www.google.com/maps/search/?api=1&query=19.025321,72.857667'
    );
  });
});
