/**
 * Call page integration: call created at mount, live pin + popup on the driver map,
 * auto-follow to the Driver tab, one utterance in flight, notice on every tab.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CallPage, { SIMULATED_NOTICE } from '../pages/call/CallPage';
import { api, type CallUtteranceResponse } from '../api';
import { TRANSLATIONS } from '../i18n/translations';

vi.mock('../pages/call/LiveMap', () => ({
  default: function MockLiveMap(props: any) {
    return (
      <div
        data-testid="live-map"
        data-provisional={props.provisional ? `${props.provisional.lat},${props.provisional.lng}` : ''}
        data-pin={props.pin ? `${props.pin.lat},${props.pin.lng}` : ''}
        data-confirmed={props.pin ? String(props.pin.confirmed) : ''}
        data-alts={String(props.alternatives.length)}
        data-docked={String(Boolean(props.docked))}
      >
        {props.popupOpen && props.popup}
      </div>
    );
  },
}));

vi.mock('../voice/tts', () => ({
  speak: (_t: string, _l: string, onEnd?: () => void) => onEnd?.(),
  getLastTtsLatencyMs: () => 0,
  cancelTTS: () => {},
  whenSpeechIdle: () => Promise.resolve(),
}));

const OK_RESPONSE: CallUtteranceResponse = {
  call_id: 'call-1',
  intent: 'LOCATE_CUSTOMER',
  entities: {},
  status: 'ok',
  pin: { lat: 19.0762, lng: 72.8776, radius_m: 22 },
  digipin: '4FK5958828',
  confidence: 0.86,
  candidates: [],
  constraints: [],
  alternatives: [],
  guide_pending: false,
  timings_ms: { intent: 1, resolve: 412, total: 530 },
  actions: [
    { to: 'customer', kind: 'show', text: 'Pin confirmed.', lang: 'hi', payload: { pin: { lat: 19.0762, lng: 72.8776, radius_m: 22 }, digipin: '4FK5958828', confidence: 0.86 } },
    {
      to: 'driver', kind: 'notify', text: 'Hari Sweets ke saamne', lang: 'ta',
      payload: {
        title: "Customer Asha's location", body: 'Hari Sweets ke saamne', lat: 19.0762, lng: 72.8776, radius_m: 22,
        digipin: '4FK5958828', confidence: 0.86, place_name: 'Hari Sweets', relation_phrase: 'opposite', distance_m: 500,
      },
    },
  ],
  trace: [{ step: 'intent', ms: 1, detail: 'LOCATE_CUSTOMER (rules)' }],
};

function renderPage() {
  return render(<MemoryRouter><CallPage /></MemoryRouter>);
}

describe('CallPage', () => {
  beforeEach(() => {
    // matchMedia present but no query matches -> phone layout with tabs
    vi.stubGlobal('matchMedia', vi.fn((q: string) => ({
      matches: false, media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    })));
    Element.prototype.scrollIntoView = vi.fn();
    vi.spyOn(api, 'createCall').mockResolvedValue({ call_id: 'call-1', customer_lang: 'hi', driver_lang: 'ta' });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('creates the call at mount and shows the simulated-call notice on every tab', async () => {
    renderPage();
    await waitFor(() => expect(api.createCall).toHaveBeenCalledTimes(1));
    expect(screen.getByRole('note').textContent).toContain(SIMULATED_NOTICE);
    for (const name of ['Driver', 'Customer']) {
      fireEvent.click(screen.getByRole('tab', { name }));
      expect(screen.getByRole('note').textContent).toContain(SIMULATED_NOTICE);
    }
    // manual choice turns auto-follow off and offers "Turn back on"
    expect(screen.getByRole('button', { name: 'Turn back on' })).toBeTruthy();
  });

  it('pin arrives: popup with place, relation, DIGIPIN and confidence; the phone flips to the driver', async () => {
    vi.spyOn(api, 'callUtterance').mockResolvedValue(OK_RESPONSE);
    renderPage();
    await waitFor(() => expect(api.createCall).toHaveBeenCalled());
    await act(async () => {
      fireEvent.click(screen.getByText(/Near a bank and behind a temple/));
    });
    await waitFor(() => {
      expect(screen.getByRole('tab', { name: 'Driver' }).getAttribute('aria-selected')).toBe('true');
    });
    // the hidden face is inert, the visible one is not
    expect(document.querySelector('.face-customer')?.hasAttribute('inert')).toBe(true);
    expect(document.querySelector('.face-driver')?.hasAttribute('inert')).toBe(false);
    expect(document.querySelector('[data-step="sent"]')?.textContent).toContain('Hari Sweets ke saamne');
    const map = screen.getByTestId('live-map');
    expect(map.getAttribute('data-pin')).toBe('19.0762,72.8776');
    expect(map.getAttribute('data-confirmed')).toBe('true');
    expect(map.getAttribute('data-docked')).toBe('true');
    expect(map.textContent).toContain('Hari Sweets');
    expect(map.textContent).toContain('opposite');
    expect(Array.from(map.querySelectorAll('.pin-digipin-group')).map(e => e.textContent)).toEqual(['4FK', '595', '8828']);
    expect(map.querySelector('.pin-conf-text')?.textContent).toContain('86%');
    // driver card shows the instruction and an ETA from the 500 m distance
    expect(screen.getByText('Hari Sweets ke saamne', { selector: '.driver-card-instruction' })).toBeTruthy();
    expect(document.querySelector('.driver-card-stats')?.textContent).toContain('2 min');
    // one status announcer, debounced
    await waitFor(() => expect(screen.getByTestId('call-announcer').textContent).toMatch(/Pin updated: Hari Sweets, opposite\. Confidence 86 percent/));
    expect(document.querySelectorAll('[role="status"]').length).toBe(1);
  });

  it('shows a provisional marker while resolving and ignores duplicate submits', async () => {
    let finish!: (r: CallUtteranceResponse) => void;
    const spy = vi.spyOn(api, 'callUtterance').mockImplementation(() => new Promise(r => { finish = r; }));
    const fix = { coords: { latitude: 19.07, longitude: 72.87, accuracy: 35 } } as GeolocationPosition;
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition: (ok: PositionCallback) => ok(fix),
        watchPosition: (ok: PositionCallback) => { ok(fix); return 1; },
        clearWatch: vi.fn(),
      },
    });
    try {
      renderPage();
      await waitFor(() => expect(api.createCall).toHaveBeenCalled());
      expect(screen.getByText('Location: precise')).toBeTruthy();
      const example = screen.getByText(/Near a bank and behind a temple/);
      await act(async () => { fireEvent.click(example); });
      await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
      expect(screen.getByTestId('live-map').getAttribute('data-provisional')).toBe('19.07,72.87');
      expect(document.querySelector('[data-step="found"].line-active')).not.toBeNull();
      // second submit while in flight is ignored
      fireEvent.click(screen.getByRole('button', { name: TRANSLATIONS.hi.call.typeInstead }));
      fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Hari Sweets' } });
      fireEvent.submit(screen.getByRole('textbox').closest('form')!);
      expect(spy).toHaveBeenCalledTimes(1);
      expect((spy.mock.calls[0][1] as any).gps).toEqual({ lat: 19.07, lng: 72.87, acc: 35 });

      await act(async () => { finish({ ...OK_RESPONSE, actions: OK_RESPONSE.actions.slice(0, 1), confidence: undefined, alternatives: [{ name: 'Hari Bakery', lat: 19.08, lng: 72.88, distance_m: 140 }] }); });
      await waitFor(() => expect(screen.getByTestId('live-map').getAttribute('data-provisional')).toBe(''));
      const map = screen.getByTestId('live-map');
      expect(map.getAttribute('data-alts')).toBe('1');
      // show payload confidence is used (0.86), on the pin and in the AI layer
      expect(map.querySelector('.pin-conf-text')?.textContent).toContain('86%');
      expect(document.querySelector('[data-step="pinned"]')?.textContent).toContain('86%');
      expect(document.querySelector('[data-step="found"].line-active')).toBeNull();
    } finally {
      Reflect.deleteProperty(navigator, 'geolocation');
    }
  });

  it('picking an alternative sends selected_pin and selected_name', async () => {
    const spy = vi.spyOn(api, 'callUtterance').mockResolvedValueOnce({
      ...OK_RESPONSE,
      status: 'ambiguous',
      pin: null,
      digipin: null,
      actions: [{ to: 'customer', kind: 'ask', text: 'Which one?', lang: 'hi', payload: { map_fallback: true, candidates: [] } }],
      alternatives: [{ name: 'Hari Sweets', lat: 19.0762, lng: 72.8776, distance_m: 90 }],
    }).mockResolvedValueOnce(OK_RESPONSE);
    renderPage();
    await waitFor(() => expect(api.createCall).toHaveBeenCalled());
    await act(async () => { fireEvent.click(screen.getByText(/Near a bank and behind a temple/)); });
    const chip = await screen.findByRole('button', { name: /Hari Sweets/ });
    await act(async () => { fireEvent.click(chip); });
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(2));
    const body = spy.mock.calls[1][1] as any;
    expect(body.selected_pin).toEqual({ lat: 19.0762, lng: 72.8776, acc: 25 });
    expect(body.selected_name).toBe('Hari Sweets');
  });

  it('recreates the call when the server forgot it (404)', async () => {
    const { ApiError } = await import('../api');
    const spy = vi.spyOn(api, 'callUtterance')
      .mockRejectedValueOnce(new ApiError('gone', 404))
      .mockResolvedValueOnce(OK_RESPONSE);
    renderPage();
    await waitFor(() => expect(api.createCall).toHaveBeenCalledTimes(1));
    await act(async () => { fireEvent.click(screen.getByText(/Near a bank and behind a temple/)); });
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(2));
    expect(api.createCall).toHaveBeenCalledTimes(2);
  });
});
