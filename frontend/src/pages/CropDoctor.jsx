import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  Stethoscope, Upload, AlertTriangle, ShieldCheck, BookOpen, Layers, Send, RefreshCw,
  ChevronDown, ChevronUp, HelpCircle, BarChart3, Activity, X, Info, ExternalLink, Leaf, Ban,
} from 'lucide-react';
import {
  apiUrl, getSupported, getSamples, createCase, postMessage, ApiError,
} from '../api/client';

/*
 * Crop Doctor (rebuild Phase 8). Renders what the API returns, nothing more:
 * - one state per Decision (INVALID_FILE, POOR_QUALITY, NOT_PLANT, OUT_OF_SCOPE, UNCERTAIN, HEALTHY,
 *   DISEASE_DETECTED); rejections from HTTP 400 carry their decision in the error body;
 * - a banner whenever genai.status is not "ok" (the reason comes from the server);
 * - probabilities labelled "model probability", with the measured held-out accuracy from /supported;
 * - sources with links and page numbers; [n] markers point into them;
 * - UNCERTAIN (and DISEASE_DETECTED confirmation) questions answered by the farmer and sent as a follow-up;
 * - coverage from /supported; samples from /samples with their source and licence.
 * No text is generated in the browser: when the server has no answer, the page says so.
 *
 * Simplified 2026-12-06 (user request: less clutter, an answer for any leaf photo):
 * - the answer comes first; measured accuracy, raw scores, validation counts, versions and the "can't do" list
 *   moved under "Technical details"; growth stage / location / symptoms are behind "Add more details";
 * - UNCERTAIN / OUT_OF_SCOPE show the model's top class as a labelled best guess;
 * - the AI second opinion (Gemini looking at the photo, server-side) is shown when the model gives no answer.
 */

const REJECTED = new Set(['INVALID_FILE', 'POOR_QUALITY', 'NOT_PLANT']);
const pct = (x) => `${(x * 100).toFixed(1)}%`;
const pretty = (s) => (s || '').replace(/_/g, ' ');

const TONE = {
  ok: 'bg-[#F3F7F4] border-[#CADACD] text-botanical-950',
  warn: 'bg-[#FEF6EE] border-[#F5D8C3] text-[#70300C]',
  stop: 'bg-[#FEF4EE] border-[#F6D0BA] text-[#8A360F]',
};
const DECISION_TONE = {
  INVALID_FILE: 'stop', POOR_QUALITY: 'stop', NOT_PLANT: 'stop', OUT_OF_SCOPE: 'warn',
  UNCERTAIN: 'warn', HEALTHY: 'ok', DISEASE_DETECTED: 'warn',
};

/* ------------------------------------------------------------------ small pieces */
const Label = ({ children, className = '' }) => (
  <div className={`font-mono text-[10px] tracking-wider uppercase text-[#6B7D70] ${className}`}>{children}</div>
);

const Cites = ({ nums, prefix = 'src' }) =>
  nums && nums.length > 0 ? (
    <span className="ml-1 whitespace-nowrap">
      {nums.map((n) => (
        <a key={n} href={`#${prefix}-${n}`}
           className="font-mono text-[10px] text-botanical-700 bg-botanical-100 border border-botanical-200 px-1 rounded mr-0.5 hover:bg-botanical-200">
          [{n}]
        </a>
      ))}
    </span>
  ) : null;

const ChemicalNotes = ({ chemicals }) => {
  const { t } = useTranslation();
  if (!chemicals || chemicals.length === 0) return null;
  return (
    <div className="mt-1.5 space-y-0.5">
      {chemicals.map((c) => (
        <div key={c.name} className="font-mono text-[10px] text-[#556B5B]">
          <span className="font-semibold text-botanical-900">{c.name}</span>
          {Object.entries(c.cibrc || {}).map(([crop, s]) => (
            <span key={crop} className="ml-2">
              {s.status === 'registered'
                ? t('cd_chem_registered', { crop: pretty(crop) })
                : t('cd_chem_not_listed', { crop: pretty(crop) })}
            </span>
          ))}
        </div>
      ))}
    </div>
  );
};

const CitedList = ({ title, items, icon }) => {
  if (!items || items.length === 0) return null;
  return (
    <div className="space-y-2">
      <Label className="flex items-center gap-1.5">{icon}{title}</Label>
      <ul className="space-y-2">
        {items.map((it, i) => (
          <li key={i} className="p-3 rounded-lg border border-[#E7E0D2] bg-white text-xs sm:text-sm text-[#3E5244] leading-relaxed">
            {it.type && (
              <span className="font-mono text-[9px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-botanical-100 text-botanical-800 border border-botanical-200 mr-2">
                {it.type}
              </span>
            )}
            {it.text}
            <Cites nums={it.citations} />
            <ChemicalNotes chemicals={it.chemicals} />
          </li>
        ))}
      </ul>
    </div>
  );
};

const GenAIBanner = ({ genai }) => {
  const { t } = useTranslation();
  if (!genai) return null;
  if (genai.status === 'ok') {
    return genai.cached ? (
      <p className="font-mono text-[10px] text-[#788A7C]" data-testid="genai-cached">{t('cd_genai_cached')}</p>
    ) : null;
  }
  return (
    <div role="status" data-testid="genai-banner"
         className={`p-3 rounded-lg border text-xs flex items-start gap-2 ${TONE.warn}`}>
      <Info className="w-4 h-4 text-[#C9531E] flex-shrink-0 mt-0.5" />
      <div>
        <div className="font-semibold">
          {genai.status === 'degraded' ? t('cd_genai_degraded') : t('cd_genai_skipped')}
        </div>
        {genai.reason && <div className="mt-0.5">{genai.reason}</div>}
        <div className="mt-0.5 text-[#8F3E10]">{t('cd_genai_kept')}</div>
      </div>
    </div>
  );
};

const SourcesPanel = ({ evidence, retrieval, prefix = 'src' }) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState({});
  if (retrieval && retrieval.status === 'INSUFFICIENT_EVIDENCE') {
    return (
      <div className={`p-3 rounded-lg border text-xs ${TONE.warn}`} data-testid="no-evidence">
        <span className="font-semibold">{t('cd_no_evidence')}: </span>{retrieval.reason}
      </div>
    );
  }
  if (!evidence || evidence.length === 0) return null;
  return (
    <div className="p-4 rounded-lg bg-[#F4EFE6] border border-[#DFD6C4] space-y-2" data-testid="sources">
      <div className="font-mono text-[10px] tracking-wider uppercase text-botanical-950 flex items-center gap-1.5">
        <BookOpen className="w-3.5 h-3.5 text-botanical-700" />
        <span>{t('cd_sources')}</span>
      </div>
      <ol className="space-y-2">
        {evidence.map((e, i) => {
          const n = i + 1;
          const href = e.url ? (e.page ? `${e.url}#page=${e.page}` : e.url) : null;
          return (
            <li key={e.chunk_id} id={`${prefix}-${n}`} className="p-2.5 rounded bg-white border border-[#E0D7C5] text-xs">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="font-mono text-botanical-700 mr-1.5">[{n}]</span>
                  <span className="font-editorial text-sm font-medium text-botanical-950">{e.title}</span>
                  <div className="text-[11px] text-[#556B5B]">
                    {e.publisher}
                    {e.page ? ` · ${t('cd_page', { page: e.page })}` : ''}
                    {e.section ? ` · ${e.section}` : ''}
                  </div>
                </div>
                {href && (
                  <a href={href} target="_blank" rel="noopener noreferrer"
                     className="font-mono text-[10px] text-botanical-800 hover:text-botanical-600 flex items-center gap-1 whitespace-nowrap">
                    {t('cd_open_source')} <ExternalLink className="w-3 h-3" />
                  </a>
                )}
              </div>
              <button type="button" onClick={() => setOpen((o) => ({ ...o, [n]: !o[n] }))}
                      className="mt-1 font-mono text-[10px] text-[#788A7C] hover:text-botanical-900">
                {open[n] ? t('cd_hide_passage') : t('cd_show_passage')}
              </button>
              {open[n] && (
                <p className="mt-1 text-[#3E5244] font-mono text-[11px] leading-relaxed whitespace-pre-line">{e.text}</p>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
};

const ProbabilityBlock = ({ topK, showCandidates }) => {
  const { t } = useTranslation();
  if (!topK || topK.length === 0) return null;
  const rows = showCandidates ? topK : topK.slice(0, 1);
  return (
    <div className="space-y-2" data-testid="probability">
      {showCandidates && <Label>{t('cd_candidates')}</Label>}
      {rows.map((p) => (
        <div key={p.label} className="space-y-1">
          <div className="flex justify-between font-mono text-xs">
            <span className="text-botanical-950">{p.display_name}</span>
            <span className="text-botanical-800">
              {t('cd_model_probability')} <span className="font-semibold">{p.probability.toFixed(2)}</span>
            </span>
          </div>
          <div className="h-1.5 rounded-full bg-[#EAE4D7] overflow-hidden">
            <div className="h-full rounded-full bg-botanical-600" style={{ width: `${Math.min(p.probability * 100, 100)}%` }} />
          </div>
        </div>
      ))}
      <p className="font-mono text-[10px] text-[#788A7C]">{t('cd_not_verified')}.</p>
    </div>
  );
};

/* measured accuracy of the served model and policy (from /supported); shown under "Technical details" */
const MeasuredText = ({ measured }) => {
  const { t } = useTranslation();
  const lab = measured?.sets?.test;
  const field = measured?.sets?.field_test;
  if (!measured) return null;
  return (
    <div className="font-mono text-[10px] text-[#788A7C] space-y-1">
      <p>{t('cd_probability_band', { tau: measured.tau_select.toFixed(2) })}</p>
      {lab && field && (
        <p data-testid="measured">
          {t('cd_measured', {
            lab: pct(lab.answered_accuracy), labN: lab.n.toLocaleString(), labCov: pct(lab.answered_coverage),
            field: pct(field.answered_accuracy), fieldN: field.n.toLocaleString(), fieldCov: pct(field.answered_coverage),
          })}
        </p>
      )}
    </div>
  );
};

/* the trained model's top class when it gives no answer (UNCERTAIN / OUT_OF_SCOPE): a hint, clearly labelled */
const BestGuess = ({ decision, top }) => {
  const { t } = useTranslation();
  if (!top || (decision !== 'UNCERTAIN' && decision !== 'OUT_OF_SCOPE')) return null;
  return (
    <div className="mt-4 p-3 rounded-lg bg-[#132E20] border border-[#235036] text-[#E4EDE7]" data-testid="best-guess">
      <div className="text-sm sm:text-base">
        {t(decision === 'UNCERTAIN' ? 'cd_best_guess' : 'cd_closest_match', { name: top.display_name })}
        <span className="ml-2 font-mono text-[11px] text-[#A6BFB0]">
          {t('cd_model_probability')} {top.probability.toFixed(2)}
        </span>
      </div>
      <div className="font-mono text-[11px] text-[#A6BFB0] mt-0.5">
        {t(decision === 'UNCERTAIN' ? 'cd_low_confidence_note' : 'cd_ood_guess_note')}
      </div>
    </div>
  );
};

/* Gemini's look at the photo when the trained model gives no answer (server: smart_system/rag/second_opinion.py) */
const SecondOpinionCard = ({ opinion, status }) => {
  const { t } = useTranslation();
  if (!opinion) {
    if (!status || status.status === 'skipped') return null;
    return (
      <p className="font-mono text-[11px] text-[#8F3E10]" data-testid="second-opinion-unavailable">
        {t('cd_so_unavailable')}{status.reason ? `: ${status.reason}` : ''}
      </p>
    );
  }
  const List = ({ title, items }) => (items && items.length > 0 ? (
    <div>
      <Label>{title}</Label>
      <ul className="mt-1 space-y-0.5 text-sm text-[#2F4436] list-disc ml-4">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  ) : null);
  const known = opinion.is_plant_leaf && opinion.condition && opinion.condition.toLowerCase() !== 'unknown';
  return (
    <div className="p-5 rounded-xl border border-[#CFC0EA] bg-[#F7F4FC] space-y-3" data-testid="second-opinion">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Label className="text-[#4B3A73]">{t('cd_so_title')}</Label>
        <span className="font-mono text-[10px] px-2 py-0.5 rounded bg-white border border-[#CFC0EA] text-[#4B3A73]">
          {t(`cd_conf_${opinion.confidence}`)}
        </span>
      </div>
      {opinion.is_plant_leaf ? (
        <p className="font-editorial text-2xl text-[#241A3A] leading-snug">
          {known ? opinion.condition : t('cd_so_unknown')}
          {opinion.crop && opinion.crop.toLowerCase() !== 'unknown' && (
            <span className="text-base text-[#5B4E78]"> · {opinion.crop}</span>
          )}
        </p>
      ) : (
        <p className="text-sm text-[#241A3A]">{t('cd_so_not_leaf')}</p>
      )}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <List title={t('cd_so_signs')} items={opinion.visible_signs} />
        <List title={t('cd_so_other')} items={opinion.other_possibilities} />
        <List title={t('cd_so_steps')} items={opinion.next_steps} />
      </div>
      <p className="text-[11px] text-[#5B4E78]">{opinion.note}</p>
    </div>
  );
};

const QuestionsForm = ({ questions, title, onSend, disabled }) => {
  const { t } = useTranslation();
  const [answers, setAnswers] = useState({});
  if (!questions || questions.length === 0) return null;
  const filled = questions.filter((_, i) => (answers[i] || '').trim());
  const send = (e) => {
    e.preventDefault();
    const lines = questions
      .map((q, i) => ((answers[i] || '').trim() ? `- ${q} ${answers[i].trim()}` : null))
      .filter(Boolean);
    if (lines.length === 0) return;
    onSend(`${t('cd_answers_prefix')}\n${lines.join('\n')}`);
    setAnswers({});
  };
  return (
    <form onSubmit={send} className="p-4 rounded-lg bg-[#FAF7F0] border border-[#E7E0D2] space-y-3" data-testid="questions">
      <Label className="flex items-center gap-1.5"><HelpCircle className="w-3.5 h-3.5 text-botanical-700" />{title}</Label>
      {questions.map((q, i) => (
        <div key={i} className="space-y-1">
          <label htmlFor={`q-${i}`} className="block text-xs text-[#223528]">{q}</label>
          <input id={`q-${i}`} type="text" value={answers[i] || ''} disabled={disabled}
                 placeholder={t('cd_answer_placeholder')}
                 onChange={(e) => setAnswers((a) => ({ ...a, [i]: e.target.value }))}
                 className="w-full px-3 py-2 text-xs rounded border border-[#E2D9C8] focus:border-botanical-700 outline-none bg-white text-botanical-950 font-sans" />
        </div>
      ))}
      <button type="submit" disabled={disabled || filled.length === 0}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-md bg-botanical-950 text-paper-50 font-mono text-xs border border-botanical-800 hover:bg-botanical-900 disabled:opacity-50">
        <Send className="w-3.5 h-3.5" /> {t('cd_send_answers')}
      </button>
    </form>
  );
};

const Coverage = ({ supported, open, setOpen }) => {
  const { t } = useTranslation();
  if (!supported) return null;
  const byCrop = {};
  supported.classes.forEach((c) => { (byCrop[c.crop] = byCrop[c.crop] || []).push(c); });
  return (
    <div className="rounded-lg border border-[#E7E0D2] bg-white" data-testid="coverage">
      <button type="button" onClick={() => setOpen(!open)}
              className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-[#FAF7F0]">
        <span className="font-mono text-xs text-botanical-950 flex items-center gap-2">
          <Leaf className="w-4 h-4 text-botanical-700" />
          {t('cd_coverage', { n: supported.classes.length })}
        </span>
        {open ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
      </button>
      {open && (
        <div className="px-4 pb-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
          {Object.entries(byCrop).map(([crop, cls]) => (
            <div key={crop}>
              <div className="font-mono text-[10px] uppercase tracking-wider text-botanical-800">{pretty(crop)}</div>
              <div className="text-[#4A5D50]">{cls.map((c) => pretty(c.condition)).join(', ')}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

const CantDo = ({ n }) => {
  const { t } = useTranslation();
  return (
    <div className="p-4 rounded-lg bg-[#FAF7F0] border border-[#E7E0D2] space-y-1.5 text-xs text-[#4A5D50]" data-testid="cant-do">
      <Label className="flex items-center gap-1.5"><Ban className="w-3.5 h-3.5 text-[#C9531E]" />{t('cd_cant_do_title')}</Label>
      <ul className="space-y-1">
        {['cd_cant_1', 'cd_cant_2', 'cd_cant_3', 'cd_cant_4'].map((k) => (
          <li key={k} className="flex items-start gap-2"><span className="text-[#C9531E]">&bull;</span><span>{t(k, { n })}</span></li>
        ))}
      </ul>
    </div>
  );
};

/* ------------------------------------------------------------------ page */
const CropDoctor = () => {
  const { t } = useTranslation();
  const [searchParams] = useSearchParams();

  const [supported, setSupported] = useState(null);
  const [samples, setSamples] = useState([]);
  const [selectedSample, setSelectedSample] = useState(null);

  const [file, setFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState('');
  const [crop, setCrop] = useState('');
  const [growthStage, setGrowthStage] = useState('');
  const [symptoms, setSymptoms] = useState('');
  const [location, setLocation] = useState('');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [showHeatmap, setShowHeatmap] = useState(false);
  const [showMore, setShowMore] = useState(false);
  const [showCandidateAdvice, setShowCandidateAdvice] = useState(false);
  const [showDetails, setShowDetails] = useState(false);
  const [coverageOpen, setCoverageOpen] = useState(false);

  const [chat, setChat] = useState([]);
  const [chatInput, setChatInput] = useState('');
  const [chatLoading, setChatLoading] = useState(false);

  const fileInputRef = useRef(null);
  const chatBottomRef = useRef(null);

  const selectSample = useCallback((s) => {
    setSelectedSample(s);
    setFile(null);
    setPreviewUrl(apiUrl(s.url));
    setCrop(s.crop ? pretty(s.crop) : '');
    setGrowthStage('');
    setSymptoms('');
    setLocation('');
    setError('');
  }, []);

  useEffect(() => {
    getSupported().then(setSupported).catch(() => setSupported(null));
    getSamples()
      .then((res) => {
        const list = res?.samples || [];
        setSamples(list);
        const wanted = searchParams.get('sample');
        const match = wanted && list.find((s) => s.id === wanted);
        if (match) selectSample(match);
      })
      .catch(() => setSamples([]));
  }, [searchParams, selectSample]);

  const handleFileChange = (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    // the server decodes and checks the file; this only avoids sending something obviously too large
    if (f.size > 10 * 1024 * 1024) {
      setError(t('cd_dec_INVALID_FILE_help'));
      return;
    }
    setError('');
    setSelectedSample(null);
    setFile(f);
    setPreviewUrl(URL.createObjectURL(f));
  };

  const handleClearImage = () => {
    setFile(null);
    setSelectedSample(null);
    setPreviewUrl('');
    setResult(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleAnalyze = async (e) => {
    e?.preventDefault();
    if (!file && !selectedSample) return;
    setLoading(true);
    setError('');
    setResult(null);
    setChat([]);
    setShowHeatmap(false);
    setShowCandidateAdvice(false);
    try {
      const r = await createCase({ file, sampleId: selectedSample?.id, crop, growthStage, symptoms, location });
      setResult(r);
      if (r.decision === 'OUT_OF_SCOPE') setCoverageOpen(true);
    } catch (err) {
      if (err instanceof ApiError && err.body?.decision) {
        // INVALID_FILE / POOR_QUALITY (too small): a decision, not a crash
        setResult({ decision: err.body.decision, messages: [err.body.message], top_k: [], evidence: [],
                    model_versions: err.body.model_versions, rejectedByServer: true });
      } else if (err instanceof ApiError && err.status !== 0) {
        setError(err.body?.message || err.message);
      } else {
        setError(t('cd_network_error'));
      }
    } finally {
      setLoading(false);
    }
  };

  const sendFollowUp = async (text) => {
    const q = (text ?? chatInput).trim();
    if (!q || !result?.case_id || chatLoading) return;
    setChat((c) => [...c, { role: 'user', text: q }]);
    setChatInput('');
    setChatLoading(true);
    try {
      const res = await postMessage(result.case_id, q);
      setChat((c) => [...c, { role: 'assistant', res }]);
    } catch (err) {
      setChat((c) => [...c, { role: 'error', text: err?.status ? (err.body?.message || err.message) : t('cd_network_error') }]);
    } finally {
      setChatLoading(false);
      setTimeout(() => chatBottomRef.current?.scrollIntoView?.({ behavior: 'smooth' }), 100);
    }
  };

  const decision = result?.decision;
  const top = result?.top_k?.[0];
  const a = result?.assessment;
  const nClasses = supported?.classes?.length ?? '';
  const answered = decision === 'HEALTHY' || decision === 'DISEASE_DETECTED';
  const hasAdvice = decision === 'HEALTHY' || decision === 'DISEASE_DETECTED' || decision === 'UNCERTAIN';
  // UNCERTAIN with an AI second opinion: the guide advice is about the model's candidates, which the photo may not
  // show at all (seen in the browser check: a rice photo got advice on maize and strawberry), so it starts collapsed
  const collapseAdvice = decision === 'UNCERTAIN' && !!result?.second_opinion;
  const adviceOpen = !collapseAdvice || showCandidateAdvice;
  const inputCls = 'w-full px-3 py-2 text-sm rounded border border-[#E2D9C8] focus:border-botanical-700 outline-none bg-white text-botanical-950 font-sans';
  const labelCls = 'block font-mono text-[10px] tracking-wider uppercase text-[#556B5B] mb-1';

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">

      {/* ── 1. HEADER ── */}
      <div className="text-left">
        <h1 className="font-editorial text-4xl sm:text-5xl font-normal text-botanical-950 tracking-tight">Crop Doctor</h1>
        <p className="text-sm text-[#4A5D50] mt-1 max-w-2xl">{t('cd_subtitle')}</p>
      </div>

      {/* ── 2. UPLOAD ── */}
      <form onSubmit={handleAnalyze} className="grid grid-cols-1 lg:grid-cols-12 gap-6 text-left">
        <div className="lg:col-span-7">
          {previewUrl ? (
            <div className="relative rounded-xl overflow-hidden border border-[#D9CFC0] bg-[#112419] aspect-[4/3] flex items-center justify-center">
              <img src={previewUrl} alt="Leaf to analyse" className="w-full h-full object-contain" />
              <button type="button" onClick={handleClearImage}
                      className="absolute top-2.5 right-2.5 bg-[#09170F]/80 text-[#E1EBE4] px-2.5 py-1 rounded font-mono text-[11px] border border-[#234B33] flex items-center gap-1">
                <X className="w-3.5 h-3.5" /> Clear
              </button>
              {selectedSample && (
                <div className="absolute bottom-2.5 left-2.5 bg-[#09170F]/80 text-[#E1EBE4] px-2 py-0.5 rounded font-mono text-[10px] border border-[#234B33]">
                  SAMPLE: {selectedSample.title}
                </div>
              )}
            </div>
          ) : (
            <div onClick={() => fileInputRef.current?.click()}
                 className="border-2 border-dashed border-[#CFC5B4] hover:border-botanical-600 hover:bg-[#F9F7F2] rounded-xl p-8 text-center cursor-pointer transition-all aspect-[4/3] flex flex-col items-center justify-center space-y-3 bg-white">
              <div className="w-12 h-12 rounded-md bg-[#F4EFE6] text-[#556B5B] flex items-center justify-center border border-[#E0D7C5]">
                <Upload className="w-6 h-6 stroke-[1.8]" />
              </div>
              <p className="font-editorial text-xl text-botanical-950">Upload a photo of one leaf</p>
              <p className="font-mono text-[11px] text-[#788A7C]">JPEG, PNG or WEBP, up to 10 MB</p>
            </div>
          )}
          <input ref={fileInputRef} type="file" accept="image/*" onChange={handleFileChange} className="hidden" data-testid="file-input" />
          {error && (
            <div role="alert" className="mt-3 p-3 rounded-lg bg-[#FEF4EE] border border-[#F6D0BA] text-xs text-[#8A360F] flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 text-[#C9531E] flex-shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}
        </div>

        <div className="lg:col-span-5 space-y-4">
          <div className="p-5 rounded-xl bg-white border border-[#E7E0D2] space-y-4">
            <div>
              <label htmlFor="cd-crop" className={labelCls}>Crop (optional)</label>
              <input id="cd-crop" type="text" list="cd-crops" placeholder="e.g. tomato, potato, maize" value={crop}
                     onChange={(e) => setCrop(e.target.value)} className={inputCls} />
              <datalist id="cd-crops">
                {(supported?.crops || []).map((c) => <option key={c} value={pretty(c)} />)}
              </datalist>
            </div>
            <button type="button" onClick={() => setShowMore(!showMore)}
                    className="font-mono text-[11px] text-botanical-800 hover:text-botanical-950 flex items-center gap-1">
              {showMore ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />} {t('cd_more_details')}
            </button>
            {showMore && (
              <div className="space-y-3">
                <div>
                  <label htmlFor="cd-sym" className={labelCls}>Symptoms you see</label>
                  <input id="cd-sym" type="text" placeholder="e.g. brown rings on lower leaves" value={symptoms}
                         onChange={(e) => setSymptoms(e.target.value)} className={inputCls} />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="cd-stage" className={labelCls}>Growth stage</label>
                    <select id="cd-stage" value={growthStage} onChange={(e) => setGrowthStage(e.target.value)} className={inputCls}>
                      <option value="">Select...</option>
                      <option value="Seedling / Nursery">Seedling / Nursery</option>
                      <option value="Vegetative">Vegetative</option>
                      <option value="Flowering">Flowering</option>
                      <option value="Fruiting / Grain filling">Fruiting / Grain filling</option>
                      <option value="Maturity / Pre-harvest">Maturity / Pre-harvest</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="cd-loc" className={labelCls}>Location</label>
                    <input id="cd-loc" type="text" placeholder="district, state" value={location}
                           onChange={(e) => setLocation(e.target.value)} className={inputCls} />
                  </div>
                </div>
              </div>
            )}
            <button type="submit" disabled={loading || (!file && !selectedSample)}
                    className="w-full inline-flex items-center justify-center gap-2 px-6 py-3 rounded-md bg-botanical-950 text-paper-50 font-medium text-sm border border-botanical-800 hover:bg-botanical-900 disabled:opacity-50 disabled:cursor-not-allowed transition-all">
              {loading ? <RefreshCw className="w-4 h-4 animate-spin text-botanical-300" /> : <Stethoscope className="w-4 h-4 text-botanical-300" />}
              <span>{loading ? t('cd_analysing') : t('cd_analyse')}</span>
            </button>
          </div>

          {/* samples: compact, licence kept on each card (CC BY attribution) */}
          {samples.length > 0 && (
            <div>
              <div className="text-[11px] font-mono tracking-wider uppercase text-[#6B7D70] mb-2">{t('cd_samples_title')}</div>
              <div className="grid grid-cols-2 gap-2">
                {samples.map((s) => {
                  const isSelected = selectedSample?.id === s.id;
                  return (
                    <button key={s.id} type="button" onClick={() => selectSample(s)}
                            title={`${s.source || ''} · ${s.licence || ''}${s.original_file ? ` · ${s.original_file}` : ''}`}
                            className={`p-1.5 rounded-lg border text-left flex items-center gap-2 transition-all ${
                              isSelected ? 'bg-[#F2ECE0] border-botanical-800 ring-1 ring-botanical-800'
                                         : 'bg-white border-[#E7E0D2] hover:border-botanical-400'}`}>
                      <img src={apiUrl(s.url)} alt={s.title} className="w-10 h-10 rounded object-cover bg-[#F4EFE6] flex-shrink-0" />
                      <div className="min-w-0">
                        <div className="text-[11px] leading-tight text-botanical-950">{s.title}</div>
                        <div className="font-mono text-[9px] text-[#7A8C7F]">{s.licence}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </form>

      {/* ── 3. RESULT ── */}
      {result && (
        <div className="space-y-6 text-left">
          <div className="rounded-xl overflow-hidden border border-[#DFD6C4] bg-white shadow-sm">
            {/* Decision header */}
            <div className="bg-[#0A1B12] text-white p-6 sm:p-7">
              <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                <div>
                  <div className="font-mono text-[10px] tracking-widest uppercase text-[#8BA594] mb-1" data-testid="decision-code">
                    {decision}
                  </div>
                  <h2 className="font-editorial text-3xl sm:text-4xl font-normal text-[#FAF7F0] tracking-tight" data-testid="decision-title">
                    {t(`cd_dec_${decision}_title`)}
                    {answered && top ? `: ${top.display_name}` : ''}
                  </h2>
                </div>
                {result.gradcam && (
                  <button type="button" onClick={() => setShowHeatmap(!showHeatmap)}
                          className="px-3 py-2 rounded-lg bg-[#1B432D] hover:bg-[#23583C] text-[#E4EDE7] font-mono text-[11px] border border-[#2E6B4A] flex items-center gap-2 self-start">
                    <Layers className="w-4 h-4 text-[#7EE7A6]" />
                    <span>{showHeatmap ? t('cd_gradcam_hide') : t('cd_gradcam_show')}</span>
                  </button>
                )}
              </div>
              <BestGuess decision={decision} top={top} />
              {showHeatmap && result.gradcam && (
                <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="h-52 rounded-lg overflow-hidden bg-black/60 border border-[#1E4330]">
                    <img src={previewUrl} alt="Original leaf" className="w-full h-full object-contain" />
                  </div>
                  <div className="space-y-1.5">
                    <div className="h-52 rounded-lg overflow-hidden bg-black/60 border border-[#276142]">
                      <img src={`data:image/png;base64,${result.gradcam.image_png_base64}`} alt="Grad-CAM" className="w-full h-full object-contain" />
                    </div>
                    <span className="font-mono text-[10px] text-[#A6BFB0] flex items-start gap-1.5">
                      <Activity className="w-3.5 h-3.5 flex-shrink-0" /> {result.gradcam.note}
                    </span>
                  </div>
                </div>
              )}
            </div>

            <div className="p-6 sm:p-7 space-y-6">
              {/* What the decision means */}
              <div className={`p-4 rounded-lg border space-y-1 ${TONE[DECISION_TONE[decision]] || TONE.warn}`} data-testid="decision-panel">
                <p className="text-sm leading-relaxed">{t(`cd_dec_${decision}_help`)}</p>
                {(result.messages || []).map((m, i) => <p key={i} className="text-xs">{m}</p>)}
                {result.quality && !result.quality.passed && result.quality.messages?.length > 0 && (
                  <ul className="text-xs list-disc ml-4 pt-1">{result.quality.messages.map((m, i) => <li key={i}>{m}</li>)}</ul>
                )}
                {REJECTED.has(decision) && (
                  <button type="button" onClick={handleClearImage} className="mt-1 font-mono text-[11px] underline">{t('cd_retake')}</button>
                )}
              </div>

              {/* AI second opinion when the trained model gives no answer */}
              <SecondOpinionCard opinion={result.second_opinion} status={result.second_opinion_status} />

              {/* Model probabilities (never for rejected or out-of-scope images) */}
              {!REJECTED.has(decision) && decision !== 'OUT_OF_SCOPE' && (
                <ProbabilityBlock topK={result.top_k} showCandidates={decision === 'UNCERTAIN'} />
              )}

              {collapseAdvice && (
                <button type="button" onClick={() => setShowCandidateAdvice(!showCandidateAdvice)} data-testid="candidate-advice-toggle"
                        className="w-full px-4 py-3 rounded-lg border border-[#E7E0D2] bg-[#FAF7F0] hover:bg-[#F2ECE0] flex items-center justify-between font-mono text-xs text-botanical-950">
                  <span>{t('cd_candidate_advice')}</span>
                  {showCandidateAdvice ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                </button>
              )}

              {adviceOpen && (<>
              {hasAdvice && <GenAIBanner genai={result.genai} />}

              {/* Validated AI assessment */}
              {a && (
                <div className="space-y-5" data-testid="assessment">
                  {a.summary && (
                    <p className="font-editorial text-lg sm:text-xl text-botanical-950 leading-relaxed">{a.summary}</p>
                  )}
                  <CitedList title={t('cd_actions')} items={a.immediate_actions} />
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                    <CitedList title={t('cd_prevention')} items={a.prevention} icon={<ShieldCheck className="w-3.5 h-3.5 text-botanical-700" />} />
                    <CitedList title={t('cd_monitoring')} items={a.monitoring} />
                  </div>
                  <CitedList title={t('cd_claims')} items={a.claims} />
                  {(a.uncertainty_and_limits || a.when_to_contact_expert) && (
                    <div className="text-xs text-[#70300C] space-y-1">
                      {a.uncertainty_and_limits && <p><span className="font-semibold">{t('cd_limits')}: </span>{a.uncertainty_and_limits}</p>}
                      {a.when_to_contact_expert && <p><span className="font-semibold">{t('cd_contact')}: </span>{a.when_to_contact_expert}</p>}
                    </div>
                  )}
                  <div className="p-3 rounded-lg border border-[#F5D8C3] bg-[#FEF6EE] text-[11px] text-[#70300C]" data-testid="safety-note">
                    <span className="font-semibold">{t('cd_safety')}: </span>{a.safety_note}
                  </div>
                </div>
              )}

              {/* Questions to narrow down an uncertain result */}
              {a && result.case_id && decision === 'UNCERTAIN' && (
                <QuestionsForm questions={a.questions_for_farmer} disabled={chatLoading} onSend={sendFollowUp}
                               title={t('cd_questions_uncertain')} />
              )}

              <SourcesPanel evidence={result.evidence} retrieval={result.retrieval} />
              </>)}

              {decision === 'OUT_OF_SCOPE' && <Coverage supported={supported} open={coverageOpen} setOpen={setCoverageOpen} />}
            </div>

            {/* Technical details: probabilities, scores, measured accuracy, validation, versions, limits */}
            <div className="border-t border-[#E7E0D2] bg-[#FAF7F0]">
              <button type="button" onClick={() => setShowDetails(!showDetails)}
                      className="w-full px-6 py-3 flex items-center justify-between text-left hover:bg-[#F2ECE0] transition-colors">
                <span className="flex items-center gap-2 font-mono text-xs text-botanical-950">
                  <BarChart3 className="w-4 h-4 text-botanical-700" /> {t('cd_details')}
                </span>
                {showDetails ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              </button>
              {showDetails && (
                <div className="p-6 border-t border-[#E7E0D2] bg-white space-y-4 text-xs" data-testid="details">
                  {(result.top_k || []).length > 0 && (
                    <div className="space-y-1 font-mono">
                      {result.top_k.map((p) => (
                        <div key={p.label} className="flex justify-between"><span>{p.label}</span><span>{p.probability.toFixed(4)}</span></div>
                      ))}
                      <div className="text-[#788A7C]">
                        plant check score {result.gate_score?.toFixed?.(3) ?? '–'} · similarity score {result.in_dist_score?.toFixed?.(3) ?? '–'}
                        {result.crop_restricted ? ' · restricted to the stated crop' : ''}
                      </div>
                    </div>
                  )}
                  <MeasuredText measured={supported?.measured} />
                  {a && (
                    <p className="font-mono text-[10px] text-[#788A7C]">
                      {t('cd_validation', { kept: a.validation.items_kept, returned: a.validation.items_returned })}
                    </p>
                  )}
                  <CantDo n={nClasses} />
                  <pre className="p-3 rounded-lg bg-[#0A1B12] text-[#7EE7A6] text-[11px] font-mono overflow-x-auto max-h-60">
                    {JSON.stringify({ model_versions: result.model_versions, genai: result.genai,
                                      second_opinion: result.second_opinion_status, retrieval: result.retrieval,
                                      prompt_version: a?.prompt_version, latency_ms: result.latency_ms }, null, 2)}
                  </pre>
                  {result.notice && <p className="font-mono text-[10px] text-[#788A7C]">{result.notice}</p>}
                </div>
              )}
            </div>
          </div>

          {/* ── 4. FOLLOW-UP (only where the knowledge base is searched) ── */}
          {result.case_id && hasAdvice && (
            <div className="p-6 rounded-xl bg-white border border-[#E7E0D2] space-y-4" data-testid="follow-up">
              <h3 className="font-editorial text-2xl text-botanical-950">{t('cd_followup_title')}</h3>
              {chat.length > 0 && (
                <div className="space-y-3 max-h-[32rem] overflow-y-auto pr-2">
                  {chat.map((m, i) => {
                    if (m.role === 'user') {
                      return (
                        <div key={i} className="flex justify-end">
                          <div className="max-w-2xl rounded-lg p-3 text-sm bg-botanical-950 text-paper-50 whitespace-pre-line">{m.text}</div>
                        </div>
                      );
                    }
                    if (m.role === 'error') {
                      return <div key={i} role="alert" className={`p-3 rounded-lg border text-xs ${TONE.stop}`}>{m.text}</div>;
                    }
                    const res = m.res;
                    const d = res.answer_detail;
                    return (
                      <div key={i} className="flex justify-start" data-testid="assistant-message">
                        <div className="max-w-2xl w-full rounded-lg p-4 text-sm bg-[#FAF7F0] border border-[#E2D9C8] text-[#223528] space-y-2.5">
                          <GenAIBanner genai={res.genai} />
                          {d?.answer?.length > 0 ? (
                            <div className="space-y-1">
                              {d.answer.map((c, j) => (
                                <p key={j}>{c.text}<Cites nums={c.citations} prefix={`m${i}`} /><ChemicalNotes chemicals={c.chemicals} /></p>
                              ))}
                            </div>
                          ) : (
                            res.genai?.status === 'ok' && <p>{t('cd_followup_no_answer')}</p>
                          )}
                          {d?.uncertainty_and_limits && <p className="text-xs text-[#70300C]">{d.uncertainty_and_limits}</p>}
                          {d?.questions_for_farmer?.length > 0 && (
                            <ul className="text-xs list-disc ml-4 text-[#4A5D50]">{d.questions_for_farmer.map((q, j) => <li key={j}>{q}</li>)}</ul>
                          )}
                          {d?.answer?.length > 0 && d.safety_note && (
                            <div className="text-[11px] text-[#70300C] bg-[#FEF6EE] p-2 rounded border border-[#F5D8C3]">{d.safety_note}</div>
                          )}
                          <SourcesPanel evidence={res.evidence} retrieval={res.retrieval} prefix={`m${i}`} />
                        </div>
                      </div>
                    );
                  })}
                  {chatLoading && (
                    <div className="font-mono text-xs text-[#556B5B] flex items-center gap-2">
                      <RefreshCw className="w-3.5 h-3.5 animate-spin text-botanical-700" /> <span>{t('cd_analysing')}</span>
                    </div>
                  )}
                  <div ref={chatBottomRef} />
                </div>
              )}
              <form onSubmit={(e) => { e.preventDefault(); sendFollowUp(); }} className="flex items-center gap-2">
                <input type="text" aria-label={t('cd_followup_placeholder')} placeholder={t('cd_followup_placeholder')}
                       value={chatInput} onChange={(e) => setChatInput(e.target.value)} disabled={chatLoading} maxLength={1000}
                       className="w-full px-3.5 py-2.5 text-sm rounded-md border border-[#E2D9C8] focus:border-botanical-700 outline-none bg-white text-botanical-950" />
                <button type="submit" disabled={chatLoading || !chatInput.trim()}
                        className="px-4 py-2.5 rounded-md bg-botanical-950 text-paper-50 font-mono text-xs border border-botanical-800 hover:bg-botanical-900 disabled:opacity-50 flex items-center gap-1.5">
                  <Send className="w-3.5 h-3.5" /> <span className="hidden sm:inline">{t('cd_send')}</span>
                </button>
              </form>
            </div>
          )}
        </div>
      )}

      {/* Coverage is always reachable */}
      {decision !== 'OUT_OF_SCOPE' && <Coverage supported={supported} open={coverageOpen} setOpen={setCoverageOpen} />}
    </div>
  );
};

export default CropDoctor;
