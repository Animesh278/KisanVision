import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Stethoscope, Upload, AlertTriangle, ShieldCheck, BookOpen, Layers, Send, RefreshCw,
  ChevronDown, ChevronUp, HelpCircle, BarChart3, Activity, X, Info, ExternalLink, Leaf, Ban, Sparkles, ScanLine,
} from 'lucide-react';
import {
  apiUrl, getSupported, getSamples, createCase, postMessage, ApiError,
} from '../api/client';
import { PHOTOS } from '../content/photos';
import { WordsUp, stagger, rise } from '../components/Motion';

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
 * Restyled 2026-12-06 (dark forest theme with a lime accent, slide-in animations); behaviour unchanged.
 */

const REJECTED = new Set(['INVALID_FILE', 'POOR_QUALITY', 'NOT_PLANT']);
const pct = (x) => `${(x * 100).toFixed(1)}%`;
const pretty = (s) => (s || '').replace(/_/g, ' ');
const EASE = [0.22, 1, 0.36, 1];

const TONE = {
  ok: 'bg-emerald-400/10 border-emerald-300/30 text-emerald-50',
  warn: 'bg-amber-400/10 border-amber-300/30 text-amber-50',
  stop: 'bg-rose-400/10 border-rose-300/30 text-rose-50',
};
const DECISION_TONE = {
  INVALID_FILE: 'stop', POOR_QUALITY: 'stop', NOT_PLANT: 'stop', OUT_OF_SCOPE: 'warn',
  UNCERTAIN: 'warn', HEALTHY: 'ok', DISEASE_DETECTED: 'warn',
};
const TONE_DOT = { ok: 'bg-emerald-300', warn: 'bg-amber-300', stop: 'bg-rose-300' };

/* collapsible body that slides open */
const Collapse = ({ open, children }) => (
  <AnimatePresence initial={false}>
    {open && (
      <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.35, ease: EASE }} className="overflow-hidden">
        {children}
      </motion.div>
    )}
  </AnimatePresence>
);

/* ------------------------------------------------------------------ small pieces */
const Label = ({ children, className = '' }) => (
  <div className={`text-[10px] font-semibold uppercase tracking-[0.16em] text-kv-sage ${className}`}>{children}</div>
);

const Cites = ({ nums, prefix = 'src' }) =>
  nums && nums.length > 0 ? (
    <span className="ml-1 whitespace-nowrap">
      {nums.map((n) => (
        <a key={n} href={`#${prefix}-${n}`}
           className="mr-0.5 rounded border border-kv-lime/30 bg-kv-lime/10 px-1 font-mono text-[10px] text-kv-lime hover:bg-kv-lime hover:text-kv-night">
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
        <div key={c.name} className="font-mono text-[10px] text-kv-sage">
          <span className="font-semibold text-kv-mist">{c.name}</span>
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
          <motion.li key={i} initial={{ opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }}
                     transition={{ delay: 0.06 * i, duration: 0.45, ease: EASE }}
                     className="rounded-xl border border-white/10 bg-white/[0.04] p-3 text-xs leading-relaxed text-kv-mist sm:text-sm">
            {it.type && (
              <span className="mr-2 rounded bg-kv-lime/15 px-1.5 py-0.5 font-mono text-[9px] uppercase tracking-wider text-kv-lime">
                {it.type}
              </span>
            )}
            {it.text}
            <Cites nums={it.citations} />
            <ChemicalNotes chemicals={it.chemicals} />
          </motion.li>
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
      <p className="font-mono text-[10px] text-kv-dim" data-testid="genai-cached">{t('cd_genai_cached')}</p>
    ) : null;
  }
  return (
    <div role="status" data-testid="genai-banner"
         className={`flex items-start gap-2 rounded-xl border p-3 text-xs ${TONE.warn}`}>
      <Info className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-300" />
      <div>
        <div className="font-semibold">
          {genai.status === 'degraded' ? t('cd_genai_degraded') : t('cd_genai_skipped')}
        </div>
        {genai.reason && <div className="mt-0.5 text-amber-100/80">{genai.reason}</div>}
        <div className="mt-0.5 text-amber-200/80">{t('cd_genai_kept')}</div>
      </div>
    </div>
  );
};

const SourcesPanel = ({ evidence, retrieval, prefix = 'src' }) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState({});
  if (retrieval && retrieval.status === 'INSUFFICIENT_EVIDENCE') {
    return (
      <div className={`rounded-xl border p-3 text-xs ${TONE.warn}`} data-testid="no-evidence">
        <span className="font-semibold">{t('cd_no_evidence')}: </span>{retrieval.reason}
      </div>
    );
  }
  if (!evidence || evidence.length === 0) return null;
  return (
    <div className="space-y-3 rounded-2xl border border-white/10 bg-kv-night/50 p-4" data-testid="sources">
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-kv-mist">
        <BookOpen className="h-3.5 w-3.5 text-kv-lime" />
        <span>{t('cd_sources')}</span>
      </div>
      <ol className="space-y-2">
        {evidence.map((e, i) => {
          const n = i + 1;
          const href = e.url ? (e.page ? `${e.url}#page=${e.page}` : e.url) : null;
          return (
            <li key={e.chunk_id} id={`${prefix}-${n}`}
                className="rounded-xl border border-white/10 bg-white/[0.04] p-3 text-xs transition-colors hover:border-kv-lime/40">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="mr-1.5 font-mono text-kv-lime">[{n}]</span>
                  <span className="text-sm font-semibold text-white">{e.title}</span>
                  <div className="text-[11px] text-kv-sage">
                    {e.publisher}
                    {e.page ? ` · ${t('cd_page', { page: e.page })}` : ''}
                    {e.section ? ` · ${e.section}` : ''}
                  </div>
                </div>
                {href && (
                  <a href={href} target="_blank" rel="noopener noreferrer"
                     className="flex items-center gap-1 whitespace-nowrap rounded-full border border-white/15 px-2.5 py-1 text-[10px] font-semibold text-kv-mist transition-colors hover:border-kv-lime hover:text-kv-lime">
                    {t('cd_open_source')} <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
              <button type="button" onClick={() => setOpen((o) => ({ ...o, [n]: !o[n] }))}
                      className="mt-1.5 font-mono text-[10px] text-kv-dim hover:text-kv-lime">
                {open[n] ? t('cd_hide_passage') : t('cd_show_passage')}
              </button>
              <Collapse open={!!open[n]}>
                <p className="mt-1.5 whitespace-pre-line font-mono text-[11px] leading-relaxed text-kv-sage">{e.text}</p>
              </Collapse>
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
    <div className="space-y-3" data-testid="probability">
      {showCandidates && <Label>{t('cd_candidates')}</Label>}
      {rows.map((p, i) => (
        <div key={p.label} className="space-y-1.5">
          <div className="flex justify-between gap-3 text-xs">
            <span className="font-medium text-white">{p.display_name}</span>
            <span className="font-mono text-kv-sage">
              {t('cd_model_probability')} <span className="font-semibold text-kv-lime">{p.probability.toFixed(2)}</span>
            </span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-white/10">
            <motion.div className="h-full rounded-full bg-gradient-to-r from-kv-lime-dark to-kv-lime"
                        initial={{ width: 0 }} animate={{ width: `${Math.min(p.probability * 100, 100)}%` }}
                        transition={{ duration: 1, ease: EASE, delay: 0.2 + 0.1 * i }} />
          </div>
        </div>
      ))}
      <p className="font-mono text-[10px] text-kv-dim">{t('cd_not_verified')}.</p>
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
    <div className="space-y-1 font-mono text-[10px] text-kv-dim">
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
const BestGuess = ({ decision, top, unusual }) => {
  const { t } = useTranslation();
  if (!top || (decision !== 'UNCERTAIN' && decision !== 'OUT_OF_SCOPE')) return null;
  const note = decision === 'UNCERTAIN' && !unusual ? 'cd_low_confidence_note' : 'cd_ood_guess_note';
  return (
    <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.25, duration: 0.5 }}
                className="mt-5 rounded-2xl border border-kv-lime/25 bg-kv-lime/[0.07] p-4 text-kv-mist" data-testid="best-guess">
      <div className="text-sm sm:text-base">
        {t(decision === 'UNCERTAIN' ? 'cd_best_guess' : 'cd_closest_match', { name: top.display_name })}
        <span className="ml-2 font-mono text-[11px] text-kv-lime">
          {t('cd_model_probability')} {top.probability.toFixed(2)}
        </span>
      </div>
      <div className="mt-0.5 font-mono text-[11px] text-kv-sage">
        {t(note)}
      </div>
    </motion.div>
  );
};

/* Gemini's look at the photo when the trained model gives no answer (server: smart_system/rag/second_opinion.py) */
const SecondOpinionCard = ({ opinion, status }) => {
  const { t } = useTranslation();
  if (!opinion) {
    if (!status || status.status === 'skipped') return null;
    return (
      <p className="font-mono text-[11px] text-amber-200/90" data-testid="second-opinion-unavailable">
        {t('cd_so_unavailable')}{status.reason ? `: ${status.reason}` : ''}
      </p>
    );
  }
  const List = ({ title, items }) => (items && items.length > 0 ? (
    <div>
      <Label className="!text-violet-200/80">{title}</Label>
      <ul className="ml-4 mt-1 list-disc space-y-0.5 text-sm text-violet-50/90">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  ) : null);
  const known = opinion.is_plant_leaf && opinion.condition && opinion.condition.toLowerCase() !== 'unknown';
  return (
    <motion.div initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, ease: EASE }}
                className="relative space-y-4 overflow-hidden rounded-2xl border border-violet-300/25 bg-gradient-to-br from-violet-500/15 via-violet-400/[0.06] to-transparent p-5"
                data-testid="second-opinion">
      <div className="pointer-events-none absolute -right-12 -top-12 h-40 w-40 rounded-full bg-violet-400/20 blur-3xl" />
      <div className="relative flex flex-wrap items-center justify-between gap-2">
        <Label className="flex items-center gap-1.5 !text-violet-200"><Sparkles className="h-3.5 w-3.5" />{t('cd_so_title')}</Label>
        <span className="rounded-full border border-violet-300/30 bg-violet-400/10 px-2.5 py-0.5 text-[10px] font-semibold text-violet-100">
          {t(`cd_conf_${opinion.confidence}`)}
        </span>
      </div>
      {opinion.is_plant_leaf ? (
        <p className="relative font-display text-2xl font-bold leading-snug text-white">
          {known ? opinion.condition : t('cd_so_unknown')}
          {opinion.crop && opinion.crop.toLowerCase() !== 'unknown' && (
            <span className="text-base font-medium text-violet-200"> · {opinion.crop}</span>
          )}
        </p>
      ) : (
        <p className="relative text-sm text-white">{t('cd_so_not_leaf')}</p>
      )}
      <div className="relative grid grid-cols-1 gap-4 md:grid-cols-3">
        <List title={t('cd_so_signs')} items={opinion.visible_signs} />
        <List title={t('cd_so_other')} items={opinion.other_possibilities} />
        <List title={t('cd_so_steps')} items={opinion.next_steps} />
      </div>
      <p className="relative text-[11px] leading-relaxed text-violet-200/80">{opinion.note}</p>
    </motion.div>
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
    <form onSubmit={send} className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.04] p-4" data-testid="questions">
      <Label className="flex items-center gap-1.5"><HelpCircle className="h-3.5 w-3.5 text-kv-lime" />{title}</Label>
      {questions.map((q, i) => (
        <div key={i} className="space-y-1">
          <label htmlFor={`q-${i}`} className="block text-xs text-kv-mist">{q}</label>
          <input id={`q-${i}`} type="text" value={answers[i] || ''} disabled={disabled}
                 placeholder={t('cd_answer_placeholder')}
                 onChange={(e) => setAnswers((a) => ({ ...a, [i]: e.target.value }))}
                 className="kv-input !py-2 text-xs" />
        </div>
      ))}
      <button type="submit" disabled={disabled || filled.length === 0} className="btn-lime !px-4 !py-2 text-xs">
        <Send className="h-3.5 w-3.5" /> {t('cd_send_answers')}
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
    <div className="rounded-2xl border border-white/10 bg-kv-card/70" data-testid="coverage">
      <button type="button" onClick={() => setOpen(!open)}
              className="flex w-full items-center justify-between rounded-2xl px-5 py-4 text-left transition-colors hover:bg-white/[0.03]">
        <span className="flex items-center gap-2 text-sm font-medium text-kv-mist">
          <Leaf className="h-4 w-4 text-kv-lime" />
          {t('cd_coverage', { n: supported.classes.length })}
        </span>
        <motion.span animate={{ rotate: open ? 180 : 0 }} transition={{ duration: 0.3 }}>
          <ChevronDown className="h-4 w-4 text-kv-sage" />
        </motion.span>
      </button>
      <Collapse open={open}>
        <div className="grid grid-cols-1 gap-3 px-5 pb-5 text-xs sm:grid-cols-2 lg:grid-cols-3">
          {Object.entries(byCrop).map(([crop, cls]) => (
            <div key={crop} className="rounded-xl border border-white/5 bg-white/[0.03] p-3">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kv-lime">{pretty(crop)}</div>
              <div className="mt-1 text-kv-sage">{cls.map((c) => pretty(c.condition)).join(', ')}</div>
            </div>
          ))}
        </div>
      </Collapse>
    </div>
  );
};

const CantDo = ({ n }) => {
  const { t } = useTranslation();
  return (
    <div className="space-y-1.5 rounded-xl border border-white/10 bg-white/[0.03] p-4 text-xs text-kv-sage" data-testid="cant-do">
      <Label className="flex items-center gap-1.5"><Ban className="h-3.5 w-3.5 text-rose-300" />{t('cd_cant_do_title')}</Label>
      <ul className="space-y-1">
        {['cd_cant_1', 'cd_cant_2', 'cd_cant_3', 'cd_cant_4'].map((k) => (
          <li key={k} className="flex items-start gap-2"><span className="text-rose-300">&bull;</span><span>{t(k, { n })}</span></li>
        ))}
      </ul>
    </div>
  );
};

/* while the server works: the stages it runs, highlighted one after another */
const Stages = () => {
  const { t } = useTranslation();
  const [k, setK] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setK((x) => Math.min(x + 1, 2)), 1400);
    return () => clearInterval(id);
  }, []);
  return (
    <ul className="space-y-1.5">
      {['cd_stage_1', 'cd_stage_2', 'cd_stage_3'].map((s, i) => (
        <li key={s} className={`flex items-center gap-2 text-[11px] transition-colors duration-500 ${i <= k ? 'text-kv-mist' : 'text-white/35'}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${i < k ? 'bg-kv-lime' : i === k ? 'animate-pulse bg-kv-lime' : 'bg-white/25'}`} />
          {t(s)}
        </li>
      ))}
    </ul>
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
  const [dragging, setDragging] = useState(false);

  const [chat, setChat] = useState([]);
  const [chatInput, setChatInput] = useState('');
  const [chatLoading, setChatLoading] = useState(false);

  const fileInputRef = useRef(null);
  const chatBottomRef = useRef(null);
  const resultRef = useRef(null);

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

  const takeFile = (f) => {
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
  const handleFileChange = (e) => takeFile(e.target.files?.[0]);
  const handleDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    takeFile(e.dataTransfer?.files?.[0]);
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

  // bring the answer into view when it arrives
  useEffect(() => {
    if (result) setTimeout(() => resultRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }), 150);
  }, [result]);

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
  // A leaf that is unlike the training photos (reason ood_energy_below_threshold) is UNCERTAIN since policy
  // 2026-12-06b, not OUT_OF_SCOPE. Its candidates are least trustworthy, so their advice also starts collapsed.
  const unusual = decision === 'UNCERTAIN' && (result?.reasons || []).includes('ood_energy_below_threshold');
  const collapseAdvice = decision === 'UNCERTAIN' && (!!result?.second_opinion || unusual);
  const adviceOpen = !collapseAdvice || showCandidateAdvice;
  const tone = DECISION_TONE[decision] || 'warn';

  return (
    <div className="pb-20">
      {/* ── 1. HEADER BAND ── */}
      <section className="relative overflow-hidden pb-28 pt-[120px]">
        <img src={PHOTOS.paddy.src} alt="" aria-hidden="true"
             className="absolute inset-0 h-full w-full animate-slow-zoom object-cover object-center opacity-60" />
        <div className="absolute inset-0 bg-gradient-to-b from-kv-night/80 via-kv-night/60 to-kv-night" />
        <div className="relative mx-auto max-w-6xl px-4 text-left sm:px-6 lg:px-8">
          <motion.span initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="kv-kicker !border-white/20 !text-white/85">
            <Stethoscope className="h-3.5 w-3.5 text-kv-lime" /> KisanVision
          </motion.span>
          <h1 className="mt-4 font-display text-5xl font-bold uppercase tracking-tight text-white sm:text-6xl">
            <WordsUp text="Crop Doctor" delay={0.1} />
          </h1>
          <motion.p initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.4 }}
                    className="mt-3 max-w-2xl text-sm text-white/80 sm:text-base">{t('cd_subtitle')}</motion.p>
        </div>
      </section>

      <div className="relative mx-auto -mt-16 max-w-6xl space-y-8 px-4 sm:px-6 lg:px-8">
        {/* ── 2. UPLOAD ── */}
        <motion.form onSubmit={handleAnalyze} initial="hidden" animate="show" variants={stagger(0.12, 0.2)}
                     className="grid grid-cols-1 gap-6 text-left lg:grid-cols-12">
          <motion.div variants={rise} className="lg:col-span-7">
            {previewUrl ? (
              <div className="relative flex aspect-[4/3] items-center justify-center overflow-hidden rounded-3xl border border-white/10 bg-kv-night shadow-2xl shadow-black/40">
                <img src={previewUrl} alt="Leaf to analyse" className="h-full w-full object-contain" />
                {loading && (
                  <>
                    <div className="absolute inset-0 bg-kv-night/40" />
                    <motion.div className="absolute inset-x-0 h-24 bg-gradient-to-b from-transparent via-kv-lime/35 to-transparent"
                                initial={{ top: '-25%' }} animate={{ top: '100%' }}
                                transition={{ duration: 1.8, repeat: Infinity, ease: 'linear' }} />
                    <div className="absolute inset-x-4 bottom-4 rounded-2xl border border-white/10 bg-kv-night/80 p-3 backdrop-blur">
                      <Stages />
                    </div>
                  </>
                )}
                <button type="button" onClick={handleClearImage}
                        className="absolute right-3 top-3 flex items-center gap-1 rounded-full border border-white/15 bg-kv-night/70 px-3 py-1 text-[11px] font-medium text-white backdrop-blur transition-colors hover:border-kv-lime hover:text-kv-lime">
                  <X className="h-3.5 w-3.5" /> Clear
                </button>
                {selectedSample && !loading && (
                  <div className="absolute bottom-3 left-3 rounded-full border border-white/10 bg-kv-night/70 px-3 py-1 font-mono text-[10px] text-kv-mist backdrop-blur">
                    SAMPLE: {selectedSample.title}
                  </div>
                )}
              </div>
            ) : (
              <div onClick={() => fileInputRef.current?.click()}
                   onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                   onDragLeave={() => setDragging(false)} onDrop={handleDrop}
                   className={`group flex aspect-[4/3] cursor-pointer flex-col items-center justify-center space-y-4 rounded-3xl border-2 border-dashed p-8 text-center backdrop-blur transition-all duration-300 ${
                     dragging ? 'scale-[1.01] border-kv-lime bg-kv-lime/10' : 'border-white/20 bg-kv-card/80 hover:border-kv-lime/70 hover:bg-kv-card'}`}>
                <span className="relative flex h-16 w-16 items-center justify-center rounded-full bg-kv-lime text-kv-night animate-pulse-ring transition-transform duration-300 group-hover:scale-110">
                  <Upload className="h-7 w-7" />
                </span>
                <p className="text-xl font-semibold text-white">Upload a photo of one leaf</p>
                <p className="text-xs text-kv-sage">Click or drop a file · JPEG, PNG or WEBP, up to 10 MB</p>
              </div>
            )}
            <input ref={fileInputRef} type="file" accept="image/*" onChange={handleFileChange} className="hidden" data-testid="file-input" />
            <AnimatePresence>
              {error && (
                <motion.div role="alert" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
                            className={`mt-3 flex items-start gap-2 rounded-xl border p-3 text-xs ${TONE.stop}`}>
                  <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0 text-rose-300" />
                  <span>{error}</span>
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>

          <motion.div variants={rise} className="space-y-4 lg:col-span-5">
            <div className="space-y-4 rounded-3xl border border-white/10 bg-kv-card/90 p-5 shadow-2xl shadow-black/30 backdrop-blur">
              <div>
                <label htmlFor="cd-crop" className="kv-label">Crop (optional)</label>
                <input id="cd-crop" type="text" list="cd-crops" placeholder="e.g. tomato, potato, maize" value={crop}
                       onChange={(e) => setCrop(e.target.value)} className="kv-input" />
                <datalist id="cd-crops">
                  {(supported?.crops || []).map((c) => <option key={c} value={pretty(c)} />)}
                </datalist>
              </div>
              <button type="button" onClick={() => setShowMore(!showMore)}
                      className="flex items-center gap-1 text-xs font-medium text-kv-sage transition-colors hover:text-kv-lime">
                {showMore ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />} {t('cd_more_details')}
              </button>
              <Collapse open={showMore}>
                <div className="space-y-3">
                  <div>
                    <label htmlFor="cd-sym" className="kv-label">Symptoms you see</label>
                    <input id="cd-sym" type="text" placeholder="e.g. brown rings on lower leaves" value={symptoms}
                           onChange={(e) => setSymptoms(e.target.value)} className="kv-input" />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="cd-stage" className="kv-label">Growth stage</label>
                      <select id="cd-stage" value={growthStage} onChange={(e) => setGrowthStage(e.target.value)} className="kv-input">
                        <option value="">Select...</option>
                        <option value="Seedling / Nursery">Seedling / Nursery</option>
                        <option value="Vegetative">Vegetative</option>
                        <option value="Flowering">Flowering</option>
                        <option value="Fruiting / Grain filling">Fruiting / Grain filling</option>
                        <option value="Maturity / Pre-harvest">Maturity / Pre-harvest</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor="cd-loc" className="kv-label">Location</label>
                      <input id="cd-loc" type="text" placeholder="district, state" value={location}
                             onChange={(e) => setLocation(e.target.value)} className="kv-input" />
                    </div>
                  </div>
                </div>
              </Collapse>
              <button type="submit" disabled={loading || (!file && !selectedSample)} className="btn-lime w-full !py-3.5 text-base">
                {loading ? <RefreshCw className="h-4 w-4 animate-spin" /> : <ScanLine className="h-4 w-4" />}
                <span>{loading ? t('cd_analysing') : t('cd_analyse')}</span>
              </button>
            </div>

            {/* samples: compact, licence kept on each card (CC BY attribution) */}
            {samples.length > 0 && (
              <div>
                <div className="mb-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-kv-sage">{t('cd_samples_title')}</div>
                <div className="grid grid-cols-2 gap-2">
                  {samples.map((s, i) => {
                    const isSelected = selectedSample?.id === s.id;
                    return (
                      <motion.button key={s.id} type="button" onClick={() => selectSample(s)}
                                     initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }}
                                     transition={{ delay: 0.3 + 0.05 * i }} whileHover={{ y: -2 }}
                                     title={`${s.source || ''} · ${s.licence || ''}${s.original_file ? ` · ${s.original_file}` : ''}`}
                                     className={`flex items-center gap-2 rounded-xl border p-1.5 text-left transition-colors ${
                                       isSelected ? 'border-kv-lime bg-kv-lime/10 ring-1 ring-kv-lime'
                                                  : 'border-white/10 bg-kv-card/80 hover:border-white/25'}`}>
                        <img src={apiUrl(s.url)} alt={s.title} className="h-11 w-11 flex-shrink-0 rounded-lg bg-kv-night object-cover" />
                        <div className="min-w-0">
                          <div className="text-[11px] leading-tight text-kv-mist">{s.title}</div>
                          <div className="font-mono text-[9px] text-kv-dim">{s.licence}</div>
                        </div>
                      </motion.button>
                    );
                  })}
                </div>
              </div>
            )}
          </motion.div>
        </motion.form>

        {/* ── 3. RESULT ── */}
        {result && (
          <motion.div key={result.case_id || decision} ref={resultRef} className="scroll-mt-24 space-y-6 text-left"
                      initial={{ opacity: 0, y: 50 }} animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.7, ease: EASE }}>
            <div className="overflow-hidden rounded-3xl border border-white/10 bg-kv-card/80 shadow-2xl shadow-black/30">
              {/* Decision header */}
              <div className="relative overflow-hidden bg-gradient-to-br from-kv-moss via-kv-forest to-kv-deep p-6 sm:p-8">
                <div className="pointer-events-none absolute -right-20 -top-24 h-64 w-64 rounded-full bg-kv-lime/10 blur-3xl" />
                <div className="relative flex flex-col justify-between gap-4 md:flex-row md:items-start">
                  <div>
                    <div className="mb-2 flex items-center gap-2 font-mono text-[10px] uppercase tracking-widest text-kv-sage" data-testid="decision-code">
                      <span className={`h-2 w-2 rounded-full ${TONE_DOT[tone]}`} />{decision}
                    </div>
                    <motion.h2 initial={{ opacity: 0, x: -24 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.15, duration: 0.6, ease: EASE }}
                               className="font-display text-3xl font-bold tracking-tight text-white sm:text-4xl" data-testid="decision-title">
                      {t(`cd_dec_${decision}_title`)}
                      {answered && top ? `: ${top.display_name}` : ''}
                    </motion.h2>
                  </div>
                  {result.gradcam && (
                    <button type="button" onClick={() => setShowHeatmap(!showHeatmap)}
                            className="flex items-center gap-2 self-start rounded-full border border-white/15 bg-white/5 px-4 py-2 text-[11px] font-semibold text-kv-mist transition-colors hover:border-kv-lime hover:text-kv-lime">
                      <Layers className="h-4 w-4 text-kv-lime" />
                      <span>{showHeatmap ? t('cd_gradcam_hide') : t('cd_gradcam_show')}</span>
                    </button>
                  )}
                </div>
                <BestGuess decision={decision} top={top} unusual={unusual} />
                <Collapse open={showHeatmap && !!result.gradcam}>
                  {result.gradcam && (
                    <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
                      <div className="h-56 overflow-hidden rounded-2xl border border-white/10 bg-black/50">
                        <img src={previewUrl} alt="Original leaf" className="h-full w-full object-contain" />
                      </div>
                      <div className="space-y-1.5">
                        <div className="h-56 overflow-hidden rounded-2xl border border-kv-lime/30 bg-black/50">
                          <img src={`data:image/png;base64,${result.gradcam.image_png_base64}`} alt="Grad-CAM" className="h-full w-full object-contain" />
                        </div>
                        <span className="flex items-start gap-1.5 font-mono text-[10px] text-kv-sage">
                          <Activity className="h-3.5 w-3.5 flex-shrink-0" /> {result.gradcam.note}
                        </span>
                      </div>
                    </div>
                  )}
                </Collapse>
              </div>

              <motion.div className="space-y-6 p-6 sm:p-8" initial="hidden" animate="show" variants={stagger(0.1, 0.25)}>
                {/* What the decision means */}
                <motion.div variants={rise} className={`space-y-1 rounded-2xl border p-4 ${TONE[tone]}`} data-testid="decision-panel">
                  <p className="text-sm leading-relaxed">{t(`cd_dec_${decision}_help`)}</p>
                  {(result.messages || []).map((m, i) => <p key={i} className="text-xs opacity-90">{m}</p>)}
                  {result.quality && !result.quality.passed && result.quality.messages?.length > 0 && (
                    <ul className="ml-4 list-disc pt-1 text-xs">{result.quality.messages.map((m, i) => <li key={i}>{m}</li>)}</ul>
                  )}
                  {REJECTED.has(decision) && (
                    <button type="button" onClick={handleClearImage} className="mt-1 text-[11px] font-semibold underline">{t('cd_retake')}</button>
                  )}
                </motion.div>

                {/* AI second opinion when the trained model gives no answer */}
                <SecondOpinionCard opinion={result.second_opinion} status={result.second_opinion_status} />

                {/* Model probabilities (never for rejected or out-of-scope images) */}
                {!REJECTED.has(decision) && decision !== 'OUT_OF_SCOPE' && (
                  <motion.div variants={rise}>
                    <ProbabilityBlock topK={result.top_k} showCandidates={decision === 'UNCERTAIN'} />
                  </motion.div>
                )}

                {collapseAdvice && (
                  <button type="button" onClick={() => setShowCandidateAdvice(!showCandidateAdvice)} data-testid="candidate-advice-toggle"
                          className="flex w-full items-center justify-between rounded-2xl border border-white/10 bg-white/[0.04] px-4 py-3 text-xs font-medium text-kv-mist transition-colors hover:border-kv-lime/40">
                    <span>{t('cd_candidate_advice')}</span>
                    {showCandidateAdvice ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                  </button>
                )}

                {adviceOpen && (<>
                {hasAdvice && <GenAIBanner genai={result.genai} />}

                {/* Validated AI assessment */}
                {a && (
                  <div className="space-y-5" data-testid="assessment">
                    {a.summary && (
                      <p className="text-lg font-medium leading-relaxed text-white sm:text-xl">{a.summary}</p>
                    )}
                    <CitedList title={t('cd_actions')} items={a.immediate_actions} />
                    <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                      <CitedList title={t('cd_prevention')} items={a.prevention} icon={<ShieldCheck className="h-3.5 w-3.5 text-kv-lime" />} />
                      <CitedList title={t('cd_monitoring')} items={a.monitoring} />
                    </div>
                    <CitedList title={t('cd_claims')} items={a.claims} />
                    {(a.uncertainty_and_limits || a.when_to_contact_expert) && (
                      <div className="space-y-1 text-xs text-amber-100/90">
                        {a.uncertainty_and_limits && <p><span className="font-semibold">{t('cd_limits')}: </span>{a.uncertainty_and_limits}</p>}
                        {a.when_to_contact_expert && <p><span className="font-semibold">{t('cd_contact')}: </span>{a.when_to_contact_expert}</p>}
                      </div>
                    )}
                    <div className={`rounded-xl border p-3 text-[11px] ${TONE.warn}`} data-testid="safety-note">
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
              </motion.div>

              {/* Technical details: probabilities, scores, measured accuracy, validation, versions, limits */}
              <div className="border-t border-white/10 bg-kv-night/40">
                <button type="button" onClick={() => setShowDetails(!showDetails)}
                        className="flex w-full items-center justify-between px-6 py-4 text-left transition-colors hover:bg-white/[0.03]">
                  <span className="flex items-center gap-2 text-xs font-semibold text-kv-mist">
                    <BarChart3 className="h-4 w-4 text-kv-lime" /> {t('cd_details')}
                  </span>
                  <motion.span animate={{ rotate: showDetails ? 180 : 0 }} transition={{ duration: 0.3 }}>
                    <ChevronDown className="h-4 w-4 text-kv-sage" />
                  </motion.span>
                </button>
                <Collapse open={showDetails}>
                  <div className="space-y-4 border-t border-white/10 p-6 text-xs" data-testid="details">
                    {(result.top_k || []).length > 0 && (
                      <div className="space-y-1 font-mono text-kv-mist">
                        {result.top_k.map((p) => (
                          <div key={p.label} className="flex justify-between"><span>{p.label}</span><span>{p.probability.toFixed(4)}</span></div>
                        ))}
                        <div className="text-kv-dim">
                          plant check score {result.gate_score?.toFixed?.(3) ?? '–'} · similarity score {result.in_dist_score?.toFixed?.(3) ?? '–'}
                          {result.crop_restricted ? ' · restricted to the stated crop' : ''}
                        </div>
                      </div>
                    )}
                    <MeasuredText measured={supported?.measured} />
                    {a && (
                      <p className="font-mono text-[10px] text-kv-dim">
                        {t('cd_validation', { kept: a.validation.items_kept, returned: a.validation.items_returned })}
                      </p>
                    )}
                    <CantDo n={nClasses} />
                    <pre className="max-h-60 overflow-x-auto rounded-xl border border-white/10 bg-kv-night p-3 font-mono text-[11px] text-kv-lime">
                      {JSON.stringify({ model_versions: result.model_versions, genai: result.genai,
                                        second_opinion: result.second_opinion_status, retrieval: result.retrieval,
                                        prompt_version: a?.prompt_version, latency_ms: result.latency_ms }, null, 2)}
                    </pre>
                    {result.notice && <p className="font-mono text-[10px] text-kv-dim">{result.notice}</p>}
                  </div>
                </Collapse>
              </div>
            </div>

            {/* ── 4. FOLLOW-UP (only where the knowledge base is searched) ── */}
            {result.case_id && hasAdvice && (
              <motion.div initial={{ opacity: 0, y: 30 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.4, duration: 0.6, ease: EASE }}
                          className="space-y-4 rounded-3xl border border-white/10 bg-kv-card/80 p-6" data-testid="follow-up">
                <h3 className="flex items-center gap-2 text-2xl font-bold text-white">
                  <span className="flex h-9 w-9 items-center justify-center rounded-full bg-kv-lime/15 text-kv-lime"><Send className="h-4 w-4" /></span>
                  {t('cd_followup_title')}
                </h3>
                {chat.length > 0 && (
                  <div className="max-h-[32rem] space-y-3 overflow-y-auto pr-2">
                    {chat.map((m, i) => {
                      if (m.role === 'user') {
                        return (
                          <motion.div key={i} initial={{ opacity: 0, x: 30 }} animate={{ opacity: 1, x: 0 }} className="flex justify-end">
                            <div className="max-w-2xl whitespace-pre-line rounded-2xl rounded-br-sm bg-kv-lime p-3 text-sm text-kv-night">{m.text}</div>
                          </motion.div>
                        );
                      }
                      if (m.role === 'error') {
                        return <div key={i} role="alert" className={`rounded-xl border p-3 text-xs ${TONE.stop}`}>{m.text}</div>;
                      }
                      const res = m.res;
                      const d = res.answer_detail;
                      return (
                        <motion.div key={i} initial={{ opacity: 0, x: -30 }} animate={{ opacity: 1, x: 0 }}
                                    className="flex justify-start" data-testid="assistant-message">
                          <div className="w-full max-w-2xl space-y-2.5 rounded-2xl rounded-bl-sm border border-white/10 bg-white/[0.04] p-4 text-sm text-kv-mist">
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
                            {d?.uncertainty_and_limits && <p className="text-xs text-amber-100/90">{d.uncertainty_and_limits}</p>}
                            {d?.questions_for_farmer?.length > 0 && (
                              <ul className="ml-4 list-disc text-xs text-kv-sage">{d.questions_for_farmer.map((q, j) => <li key={j}>{q}</li>)}</ul>
                            )}
                            {d?.answer?.length > 0 && d.safety_note && (
                              <div className={`rounded-lg border p-2 text-[11px] ${TONE.warn}`}>{d.safety_note}</div>
                            )}
                            <SourcesPanel evidence={res.evidence} retrieval={res.retrieval} prefix={`m${i}`} />
                          </div>
                        </motion.div>
                      );
                    })}
                    {chatLoading && (
                      <div className="flex items-center gap-2 text-xs text-kv-sage">
                        <RefreshCw className="h-3.5 w-3.5 animate-spin text-kv-lime" /> <span>{t('cd_analysing')}</span>
                      </div>
                    )}
                    <div ref={chatBottomRef} />
                  </div>
                )}
                <form onSubmit={(e) => { e.preventDefault(); sendFollowUp(); }} className="flex items-center gap-2">
                  <input type="text" aria-label={t('cd_followup_placeholder')} placeholder={t('cd_followup_placeholder')}
                         value={chatInput} onChange={(e) => setChatInput(e.target.value)} disabled={chatLoading} maxLength={1000}
                         className="kv-input !rounded-full !px-5 !py-3" />
                  <button type="submit" disabled={chatLoading || !chatInput.trim()} className="btn-lime !px-5 !py-3">
                    <Send className="h-4 w-4" /> <span className="hidden sm:inline">{t('cd_send')}</span>
                  </button>
                </form>
              </motion.div>
            )}
          </motion.div>
        )}

        {/* Coverage is always reachable */}
        {decision !== 'OUT_OF_SCOPE' && <Coverage supported={supported} open={coverageOpen} setOpen={setCoverageOpen} />}
      </div>
    </div>
  );
};

export default CropDoctor;
