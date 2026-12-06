/**
 * Crop Doctor API client (rebuild Phase 8). One place for the base URL and the routes.
 *
 * Base URL: REACT_APP_API_BASE (set at build / start time), default http://127.0.0.1:8000.
 * Routes (ai_api/routes): GET /api/v1/health, GET /api/v1/crop-doctor/supported, GET /api/v1/crop-doctor/samples,
 * POST /api/v1/crop-doctor/cases (multipart), POST /api/v1/crop-doctor/cases/{id}/messages (JSON).
 *
 * Errors are thrown as ApiError with the HTTP status and the server's ErrorResponse body
 * ({error, message, decision?, model_versions?}); a network failure has status 0.
 */
export const API_BASE = (process.env.REACT_APP_API_BASE ?? 'http://127.0.0.1:8000').replace(/\/+$/, '');

const CD = '/api/v1/crop-doctor';

export class ApiError extends Error {
  constructor(status, body) {
    super((body && body.message) || (status === 0 ? 'network_error' : `HTTP ${status}`));
    this.status = status;
    this.body = body || {};
  }
}

/** Absolute URL for a server path such as /samples/field/x.jpg. */
export const apiUrl = (path) => (/^https?:\/\//.test(path) ? path : `${API_BASE}${path}`);

async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(apiUrl(path), options);
  } catch (e) {
    throw new ApiError(0, { error: 'network_error', message: '' });
  }
  let body = null;
  try {
    body = await res.json();
  } catch (e) {
    body = null;
  }
  if (!res.ok) throw new ApiError(res.status, body);
  return body;
}

export const getHealth = () => request('/api/v1/health');
export const getSupported = () => request(`${CD}/supported`);
export const getSamples = () => request(`${CD}/samples`);

/** Create a case from an uploaded File or a sample id, with optional farmer context. Resolves to a CaseResponse. */
export function createCase({ file, sampleId, crop, growthStage, symptoms, location }) {
  const form = new FormData();
  if (file) form.append('file', file);
  else if (sampleId) form.append('sample_id', sampleId);
  if (crop) form.append('crop', crop);
  if (growthStage) form.append('growth_stage', growthStage);
  if (symptoms) form.append('symptoms', symptoms);
  if (location) form.append('location', location);
  return request(`${CD}/cases`, { method: 'POST', body: form });
}

/** Follow-up question on a stored case. The server uses its stored facts, never facts sent by the client. */
export const postMessage = (caseId, question) =>
  request(`${CD}/cases/${encodeURIComponent(caseId)}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  });
