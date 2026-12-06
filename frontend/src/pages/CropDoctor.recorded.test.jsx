/**
 * The Crop Doctor page rendered from REAL backend responses (rebuild Phase 8).
 * The files in src/__fixtures__/api were recorded from the running API with
 *   python execution/probe_api_cases.py --samples --save-raw frontend/src/__fixtures__/api --out .tmp/fixtures_run.json
 *     --case too_small.jpg --case not_an_image.jpg --case "unsupported_crop.jpg|crop=rice"
 * (too_small.jpg: a 100x100 photo; not_an_image.jpg: a text file; unsupported_crop.jpg: a copy of
 * tests/fixtures/images/healthy_leaf_lab.jpg, the only OUT_OF_SCOPE case since policy effb0-v3-policy-2026-12-06b;
 * Grad-CAM image bytes blanked; server started with KV_GENAI=false so no quota is spent). Last recorded 2026-12-06
 * for policy 2026-12-06b. Re-record them after a model, policy or API change.
 */
import React from 'react';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import i18n from '../i18n';
import CropDoctor from './CropDoctor';
import * as client from '../api/client';

jest.mock('../api/client', () => {
  class ApiError extends Error {
    constructor(status, body) { super((body && body.message) || 'err'); this.status = status; this.body = body || {}; }
  }
  return { ApiError, apiUrl: (p) => p, getHealth: jest.fn(), getSupported: jest.fn(), getSamples: jest.fn(),
           createCase: jest.fn(), postMessage: jest.fn() };
});

const fs = require('fs');
const path = require('path');
const DIR = path.join(__dirname, '..', '__fixtures__', 'api');
const RECORDED = fs.readdirSync(DIR).filter((f) => f.endsWith('.json')).sort()
  .map((f) => [f.replace('.json', ''), JSON.parse(fs.readFileSync(path.join(DIR, f), 'utf8'))]);
const REJECTED = new Set(['INVALID_FILE', 'POOR_QUALITY', 'NOT_PLANT']);
const TITLES = {
  INVALID_FILE: 'File could not be read', POOR_QUALITY: 'Photo quality too low', NOT_PLANT: 'Not recognised as a plant leaf',
  OUT_OF_SCOPE: 'Outside what this model covers', UNCERTAIN: 'Uncertain', HEALTHY: 'Most likely a healthy leaf',
  DISEASE_DETECTED: 'Most likely disease',
};

beforeEach(() => {
  i18n.changeLanguage('en');
  client.getHealth.mockResolvedValue({ status: 'ok' });
  client.getSupported.mockResolvedValue(null);
  client.getSamples.mockResolvedValue({ samples: [{ id: 'x', title: 'A sample', url: '/x.jpg' }] });
});

test('every decision state is covered by a recording', () => {
  const decisions = new Set(RECORDED.map(([, r]) => r.body.decision));
  expect([...decisions].sort()).toEqual(Object.keys(TITLES).sort());
});

test.each(RECORDED)('%s renders the recorded decision honestly', async (name, rec) => {
  const body = rec.body;
  if (rec.http === 200) client.createCase.mockResolvedValueOnce(body);
  else client.createCase.mockRejectedValueOnce(new client.ApiError(rec.http, body));
  render(<MemoryRouter><CropDoctor /></MemoryRouter>);
  fireEvent.click(await screen.findByText('A sample'));
  fireEvent.click(screen.getByRole('button', { name: /analyse photo/i }));
  const title = await screen.findByTestId('decision-title');

  expect(screen.getByTestId('decision-code')).toHaveTextContent(body.decision);
  expect(title).toHaveTextContent(TITLES[body.decision]);
  const panel = screen.getByTestId('decision-panel');
  if (rec.http === 200) (body.messages || []).forEach((m) => expect(panel).toHaveTextContent(m));
  else expect(panel).toHaveTextContent(body.message);

  if (REJECTED.has(body.decision) || body.decision === 'OUT_OF_SCOPE') {
    expect(screen.queryByTestId('probability')).toBeNull();
  } else {
    expect(within(screen.getByTestId('probability')).getByText(body.top_k[0].display_name)).toBeInTheDocument();
  }
  // UNCERTAIN with a second opinion, or on a leaf unlike the training photos: the advice about the model's
  // candidates starts collapsed behind a toggle; open it before checking the banner and the sources
  const collapsed = body.decision === 'UNCERTAIN'
    && (!!body.second_opinion || (body.reasons || []).includes('ood_energy_below_threshold'));
  if (collapsed) {
    expect(screen.queryByTestId('sources')).toBeNull();
    fireEvent.click(screen.getByTestId('candidate-advice-toggle'));
  } else {
    expect(screen.queryByTestId('candidate-advice-toggle')).toBeNull();
  }
  const genai = body.genai;
  // the GenAI banner is shown only where an explanation is attempted (not for rejected or out-of-scope photos)
  if (genai && genai.status !== 'ok' && !REJECTED.has(body.decision) && body.decision !== 'OUT_OF_SCOPE') {
    expect(screen.getByTestId('genai-banner')).toHaveTextContent(genai.reason);
  } else {
    expect(screen.queryByTestId('genai-banner')).toBeNull();
  }
  if ((body.evidence || []).length > 0) {
    const src = screen.getByTestId('sources');
    body.evidence.forEach((e) => expect(src).toHaveTextContent(e.title));
  } else {
    expect(screen.queryByTestId('sources')).toBeNull();
  }
  expect(screen.queryByText(/verified confidence/i)).toBeNull();
});
