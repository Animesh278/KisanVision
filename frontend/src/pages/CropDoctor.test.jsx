import React from 'react';
import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import '../i18n';
import i18n from '../i18n';
import CropDoctor from './CropDoctor';
import * as client from '../api/client';

jest.mock('../api/client', () => {
  class ApiError extends Error {
    constructor(status, body) { super((body && body.message) || 'err'); this.status = status; this.body = body || {}; }
  }
  return {
    ApiError,
    apiUrl: (p) => `http://api${p}`,
    getHealth: jest.fn(),
    getSupported: jest.fn(),
    getSamples: jest.fn(),
    createCase: jest.fn(),
    postMessage: jest.fn(),
  };
});

const VERSIONS = { classifier: 'effb0-v2', gate: 'plant_gate-v1', policy: 'p', preprocessing: 'kv-eval-v1', index: 'kb-x' };
const SUPPORTED = {
  crops: ['potato', 'tomato'],
  classes: [
    { label: 'tomato__early_blight', crop: 'tomato', condition: 'early_blight', display_name: 'Tomato: Early blight', healthy: false },
    { label: 'tomato__healthy', crop: 'tomato', condition: 'healthy', display_name: 'Tomato: Healthy', healthy: true },
    { label: 'potato__late_blight', crop: 'potato', condition: 'late_blight', display_name: 'Potato: Late blight', healthy: false },
  ],
  model_versions: VERSIONS,
  measured: { source: 'r.json', policy: 'p', tau_select: 0.8507,
              sets: { test: { n: 5431, answered_coverage: 0.9495, answered_accuracy: 0.999 },
                      field_test: { n: 227, answered_coverage: 0.3128, answered_accuracy: 0.8451 } } },
};
const SAMPLE = { id: 's1', title: 'Field photo: disease (potato)', url: '/samples/field/s1.jpg', crop: 'potato',
                 source: 'PlantDoc (official test split)', licence: 'CC-BY-4.0' };
const EVIDENCE = [{ chunk_id: 'c1', title: 'AESA based IPM package: Tomato', publisher: 'NIPHM',
                    url: 'https://niphm.gov.in/IPMPackages/Tomato.pdf', page: 29, section: 'Early blight',
                    text: 'Early blight: dark spots with concentric rings.' }];
const TOP = [
  { label: 'tomato__early_blight', crop: 'tomato', condition: 'early_blight', display_name: 'Tomato: Early blight', probability: 0.93 },
  { label: 'tomato__septoria_leaf_spot', crop: 'tomato', condition: 'septoria_leaf_spot', display_name: 'Tomato: Septoria leaf spot', probability: 0.04 },
];
const ASSESSMENT = {
  summary: 'The top class is early blight.',
  claims: [{ text: 'Early blight shows concentric rings.', chunk_ids: ['c1'], citations: [1], chemicals: [] }],
  immediate_actions: [{ type: 'chemical', text: 'Spray Mancozeb 75% WP @ 2.5 g/l.', chunk_ids: ['c1'], citations: [1],
                        chemicals: [{ name: 'mancozeb', cibrc: { tomato: { status: 'registered', targets: ['early blight'] } } }] }],
  monitoring: [], prevention: [],
  uncertainty_and_limits: 'Photo-based only.', questions_for_farmer: ['Are the rings on older leaves first?'],
  when_to_contact_expert: 'If it spreads fast.', citations: [], safety_note: 'Use only registered pesticides.',
  validation: { items_returned: 3, items_with_valid_citations: 2, items_kept: 2, citation_validity: 0.667,
                dropped: [], blocked_chemicals: [], blocked_doses: [], implausible_doses: [] },
  facts: {}, prompt_version: 'advisor-v1',
};

function caseOf(decision, over = {}) {
  return {
    case_id: 'a'.repeat(32), created_at: 'now', decision, reasons: [], messages: [`server message for ${decision}`],
    top_k: TOP, crop_restricted: false, gate_score: 0.99, in_dist_score: 9.1, quality: null, context: {},
    gradcam: null, evidence: [], retrieval: { status: 'not_run', reason: 'not run' }, assessment: null,
    genai: { status: 'skipped', reason: 'No GenAI assessment for this decision.' }, model_versions: VERSIONS,
    latency_ms: 100, notice: 'Research prototype.', ...over,
  };
}

async function runSample(response, analyse = /analyse photo/i) {
  if (response instanceof Error) client.createCase.mockRejectedValueOnce(response);
  else client.createCase.mockResolvedValueOnce(response);
  render(<MemoryRouter><CropDoctor /></MemoryRouter>);
  fireEvent.click(await screen.findByText(SAMPLE.title));
  fireEvent.click(screen.getByRole('button', { name: analyse }));
  await screen.findByTestId('decision-title');
}

beforeEach(() => {
  i18n.changeLanguage('en');
  client.getHealth.mockResolvedValue({ status: 'ok', model_versions: VERSIONS, genai_model: 'gemini-3.6-flash' });
  client.getSupported.mockResolvedValue(SUPPORTED);
  client.getSamples.mockResolvedValue({ samples: [SAMPLE], note: '' });
  client.createCase.mockReset();
  client.postMessage.mockReset();
});

test('sample is sent by id with its crop and labelled with source and licence', async () => {
  await runSample(caseOf('HEALTHY'));
  expect(client.createCase).toHaveBeenCalledWith(expect.objectContaining({ sampleId: 's1', crop: 'potato', file: null }));
  expect(screen.getByText('CC-BY-4.0')).toBeInTheDocument();
  expect(screen.getByText(/Sample images \(not farmer uploads\)/)).toBeInTheDocument();
});

test.each([
  ['NOT_PLANT', /Not recognised as a plant leaf/],
  ['POOR_QUALITY', /Photo quality too low/],
  ['INVALID_FILE', /File could not be read/],
])('%s is a rejection: no probabilities, no sources, retake offered', async (decision, title) => {
  await runSample(caseOf(decision, { top_k: [], case_id: undefined }));
  expect(screen.getByTestId('decision-title')).toHaveTextContent(title);
  expect(screen.getByText(`server message for ${decision}`)).toBeInTheDocument();
  expect(screen.queryByTestId('probability')).toBeNull();
  expect(screen.queryByTestId('sources')).toBeNull();
  expect(screen.queryByTestId('genai-banner')).toBeNull();
  expect(screen.getByText(/Try another photo/)).toBeInTheDocument();
});

test('HTTP 400 with a decision (too small / unreadable) is shown as that decision, not as a crash', async () => {
  await runSample(new client.ApiError(400, { error: 'image_too_small', message: 'The image is smaller than 224 px.',
                                             decision: 'POOR_QUALITY', model_versions: VERSIONS }));
  expect(screen.getByTestId('decision-title')).toHaveTextContent(/Photo quality too low/);
  expect(screen.getByText('The image is smaller than 224 px.')).toBeInTheDocument();
});

test('OUT_OF_SCOPE shows the coverage list from /supported and no probabilities', async () => {
  await runSample(caseOf('OUT_OF_SCOPE'));
  expect(screen.getByTestId('decision-title')).toHaveTextContent(/Outside what this model covers/);
  expect(screen.queryByTestId('probability')).toBeNull();
  const cov = screen.getByTestId('coverage');
  expect(within(cov).getByText(/3 classes/)).toBeInTheDocument();
  expect(within(cov).getByText(/early blight, healthy/)).toBeInTheDocument();
  // the model's closest class is still shown, labelled as a weak hint
  expect(screen.getByTestId('best-guess')).toHaveTextContent('Closest known disease: Tomato: Early blight');
  expect(screen.queryByTestId('genai-banner')).toBeNull();
});

test('a photo the model cannot answer shows the AI second opinion, without changing the decision', async () => {
  await runSample(caseOf('OUT_OF_SCOPE', {
    second_opinion: { is_plant_leaf: true, crop: 'chilli', condition: 'Leaf curl virus', confidence: 'medium',
                      visible_signs: ['Leaves curl upward.'], other_possibilities: ['Thrips damage'],
                      next_steps: ['Remove badly curled plants.'], removed_sentences: 1,
                      note: 'AI second opinion from Gemini. It is not the trained model.', prompt_version: 'so-v1' },
    second_opinion_status: { status: 'ok', model: 'g' } }));
  expect(screen.getByTestId('decision-code')).toHaveTextContent('OUT_OF_SCOPE');
  const so = screen.getByTestId('second-opinion');
  expect(so).toHaveTextContent('AI second opinion (Gemini)');
  expect(so).toHaveTextContent('Leaf curl virus');
  expect(so).toHaveTextContent('chilli');
  expect(so).toHaveTextContent('medium confidence');
  expect(so).toHaveTextContent('Remove badly curled plants.');
  expect(so).toHaveTextContent('It is not the trained model.');
});

test('a failed second opinion is stated, not hidden', async () => {
  await runSample(caseOf('UNCERTAIN', { second_opinion: null,
                                        second_opinion_status: { status: 'degraded', reason: 'The AI second opinion failed (timeout).' } }));
  expect(screen.getByTestId('second-opinion-unavailable')).toHaveTextContent('timeout');
  expect(screen.queryByTestId('candidate-advice-toggle')).toBeNull();   // no second opinion: advice stays open
});

test('UNCERTAIN with a second opinion collapses the advice about the model candidates', async () => {
  await runSample(caseOf('UNCERTAIN', {
    assessment: { ...ASSESSMENT, immediate_actions: [] }, evidence: EVIDENCE, retrieval: { status: 'ok' },
    genai: { status: 'ok', model: 'g' },
    second_opinion: { is_plant_leaf: true, crop: 'rice', condition: 'brown spot', confidence: 'high',
                      visible_signs: [], other_possibilities: [], next_steps: [], removed_sentences: 0,
                      note: 'AI second opinion.', prompt_version: 'so-v1' },
    second_opinion_status: { status: 'ok', model: 'g' } }));
  expect(screen.getByTestId('second-opinion')).toHaveTextContent('brown spot');
  expect(screen.queryByTestId('assessment')).toBeNull();
  expect(screen.queryByTestId('sources')).toBeNull();
  fireEvent.click(screen.getByTestId('candidate-advice-toggle'));
  expect(screen.getByTestId('assessment')).toBeInTheDocument();
  expect(screen.getByTestId('sources')).toBeInTheDocument();
  expect(screen.getByTestId('best-guess')).toHaveTextContent('Best guess: Tomato: Early blight');
});

test('a leaf unlike the training photos is UNCERTAIN with a best guess, and its advice starts collapsed', async () => {
  await runSample(caseOf('UNCERTAIN', {
    reasons: ['ood_energy_below_threshold'], messages: ['The photo looks different from the photos the model learned from.'],
    assessment: { ...ASSESSMENT, immediate_actions: [] }, evidence: EVIDENCE, retrieval: { status: 'ok' },
    genai: { status: 'ok', model: 'g' }, second_opinion: null, second_opinion_status: { status: 'skipped' } }));
  expect(screen.getByTestId('decision-title')).toHaveTextContent(/Uncertain/);
  expect(screen.getByTestId('best-guess')).toHaveTextContent('Best guess: Tomato: Early blight');
  expect(screen.getByTestId('best-guess')).toHaveTextContent(/unlike the photos the model learned from/);
  expect(screen.getByTestId('probability')).toBeInTheDocument();
  expect(screen.queryByTestId('assessment')).toBeNull();
  fireEvent.click(screen.getByTestId('candidate-advice-toggle'));
  expect(screen.getByTestId('assessment')).toBeInTheDocument();
});

test('UNCERTAIN lists candidates as model probabilities and sends the farmer answers as a follow-up', async () => {
  client.postMessage.mockResolvedValue({ case_id: 'a'.repeat(32), decision: 'UNCERTAIN', answer: null, answer_detail: null,
                                         evidence: [], retrieval: { status: 'ok' },
                                         genai: { status: 'degraded', reason: 'Gemini call failed (timeout).' },
                                         conversation: [], model_versions: VERSIONS });
  await runSample(caseOf('UNCERTAIN', { assessment: { ...ASSESSMENT, immediate_actions: [] }, evidence: EVIDENCE,
                                        retrieval: { status: 'ok' }, genai: { status: 'ok', model: 'g' } }));
  expect(screen.getByTestId('decision-title')).toHaveTextContent(/Uncertain/);
  const prob = screen.getByTestId('probability');
  expect(within(prob).getByText('Candidates')).toBeInTheDocument();
  expect(within(prob).getByText('Tomato: Septoria leaf spot')).toBeInTheDocument();
  expect(within(prob).getByText(/Not a verified likelihood/)).toBeInTheDocument();
  expect(screen.queryByText(/verified confidence/i)).toBeNull();
  const qs = screen.getByTestId('questions');
  expect(within(qs).getByText('Questions to narrow it down')).toBeInTheDocument();
  fireEvent.change(within(qs).getByLabelText('Are the rings on older leaves first?'), { target: { value: 'yes' } });
  fireEvent.click(within(qs).getByRole('button', { name: /send answers/i }));
  await waitFor(() => expect(client.postMessage).toHaveBeenCalled());
  expect(client.postMessage.mock.calls[0][1]).toMatch(/Are the rings on older leaves first\? yes/);
  // the follow-up failed upstream: the banner says so, and no text is invented in the browser
  const msg = await screen.findByTestId('assistant-message');
  expect(within(msg).getByTestId('genai-banner')).toHaveTextContent(/AI explanation unavailable/);
  expect(within(msg).getByText(/timeout/)).toBeInTheDocument();
});

test('DISEASE_DETECTED shows the validated assessment, citations, CIB&RC note, sources with page links and the measured band', async () => {
  await runSample(caseOf('DISEASE_DETECTED', { assessment: ASSESSMENT, evidence: EVIDENCE, retrieval: { status: 'ok' },
                                              genai: { status: 'ok', model: 'gemini-3.6-flash', latency_ms: 6000 } }));
  expect(screen.getByTestId('decision-title')).toHaveTextContent('Most likely disease: Tomato: Early blight');
  expect(screen.queryByTestId('genai-banner')).toBeNull();
  expect(screen.getByText('The top class is early blight.')).toBeInTheDocument();
  expect(screen.getByText(/CIB&RC: registered for tomato/)).toBeInTheDocument();
  expect(screen.getByTestId('safety-note')).toHaveTextContent('Use only registered pesticides.');
  // measured accuracy, threshold and validation counts sit under "Technical details"
  expect(screen.queryByTestId('measured')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /technical details/i }));
  expect(screen.getByText(/2 of 3 AI statements kept/)).toBeInTheDocument();
  const link = within(screen.getByTestId('sources')).getByRole('link', { name: /open document/i });
  expect(link).toHaveAttribute('href', 'https://niphm.gov.in/IPMPackages/Tomato.pdf#page=29');
  expect(screen.getAllByRole('link', { name: '[1]' })[0]).toHaveAttribute('href', '#src-1');
  expect(screen.getByTestId('measured')).toHaveTextContent('lab photos 99.9% (5,431 photos, 95.0% answered)');
  expect(screen.getByTestId('measured')).toHaveTextContent('field photos 84.5% (227 photos, 31.3% answered)');
  expect(screen.getByText(/at least 0.85/)).toBeInTheDocument();
});

test('HEALTHY with degraded GenAI shows the banner with the server reason and keeps the sources', async () => {
  await runSample(caseOf('HEALTHY', { evidence: EVIDENCE, retrieval: { status: 'ok' },
                                      genai: { status: 'degraded', model: 'g', reason: 'Gemini call failed (ClientError 429 daily quota).' } }));
  expect(screen.getByTestId('decision-title')).toHaveTextContent(/Most likely a healthy leaf/);
  expect(screen.getByTestId('genai-banner')).toHaveTextContent('AI explanation unavailable');
  expect(screen.getByTestId('genai-banner')).toHaveTextContent('daily quota');
  expect(screen.getByTestId('sources')).toBeInTheDocument();
  expect(screen.queryByTestId('assessment')).toBeNull();
});

test('no evidence is stated, not hidden', async () => {
  await runSample(caseOf('DISEASE_DETECTED', { retrieval: { status: 'INSUFFICIENT_EVIDENCE', reason: 'The knowledge base has no extension document on this crop and condition.' },
                                              genai: { status: 'skipped', reason: 'No retrieved passage.' } }));
  expect(screen.getByTestId('no-evidence')).toHaveTextContent('no extension document');
  expect(screen.getByTestId('genai-banner')).toHaveTextContent('No AI explanation');
});

test('a network failure shows an error and no made-up result', async () => {
  client.createCase.mockRejectedValueOnce(new client.ApiError(0, { error: 'network_error', message: '' }));
  render(<MemoryRouter><CropDoctor /></MemoryRouter>);
  fireEvent.click(await screen.findByText(SAMPLE.title));
  fireEvent.click(screen.getByRole('button', { name: /analyse photo/i }));
  expect(await screen.findByRole('alert')).toHaveTextContent(/Could not reach the Crop Doctor server/);
  expect(screen.queryByTestId('decision-title')).toBeNull();
});

test('state strings exist in Hindi; only English and Hindi are offered', async () => {
  expect(Object.keys(i18n.options.resources).sort()).toEqual(['en', 'hi']);
  i18n.changeLanguage('hi');
  await runSample(caseOf('NOT_PLANT', { top_k: [], case_id: undefined }), /फ़ोटो का विश्लेषण करें/);
  expect(screen.getByTestId('decision-title')).toHaveTextContent('पौधे की पत्ती के रूप में नहीं पहचाना गया');
  await act(async () => { await i18n.changeLanguage('en'); });
});
