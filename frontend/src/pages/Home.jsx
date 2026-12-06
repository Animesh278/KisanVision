import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  ArrowUpRight, ArrowRight, ArrowLeft, Camera, ScanSearch, ClipboardList, Leaf, Images, BookOpen, ShieldCheck,
  Cpu, ScanEye, Languages, Sparkles, CheckCircle2, HelpCircle, Ban, Stethoscope, ChevronDown,
} from 'lucide-react';
import { apiUrl, getSamples, getSupported } from '../api/client';
import { PHOTOS } from '../content/photos';
import { Reveal, WordsUp, CountUp, stagger, rise, slideIn } from '../components/Motion';

/*
 * Home (2026-12-06 redesign, after an agriculture landing-page template: photo hero, logo strip, stats, photo cards).
 * Every number shown is either read from the API (/supported: classes, crops, measured field accuracy) or, when the
 * API is not reachable, the value from the README results table for the served model effb0-v3.
 */
const FALLBACK = { crops: 14, classes: 38, fieldAccuracy: 89.4, fieldAnswered: 41.4 };
const KB = { passages: 1694, guides: 22 };   // smart_system/rag/kb/manifest.json: 1,694 passages; 13 NIPHM + 9 others

const BUILT_WITH = [
  { icon: Leaf, name: 'PlantVillage' },
  { icon: Images, name: 'PlantDoc field photos' },
  { icon: BookOpen, name: 'NIPHM IPM packages' },
  { icon: ShieldCheck, name: 'CIB&RC registrations' },
  { icon: Cpu, name: 'EfficientNet-B0' },
  { icon: ScanEye, name: 'OpenAI CLIP plant check' },
  { icon: Languages, name: 'multilingual-e5 search' },
  { icon: Sparkles, name: 'Google Gemini' },
];

const STEPS = [
  { icon: Camera, title: 'Take a photo', text: 'One leaf, close up, in daylight. Or pick one of the sample photos.' },
  { icon: ScanSearch, title: 'Get the likely problem', text: 'A model trained for this job checks 38 diseases and healthy classes on 14 crops, and says so when it is not sure.' },
  { icon: ClipboardList, title: 'See what to do', text: 'Advice from government and university extension guides, with the document and page shown for every line.' },
];

const OUTCOMES = [
  { icon: Stethoscope, title: 'A diagnosis with sources', text: 'The disease, the model probability, and what the extension guides say to do now, to prevent it and to watch for.' },
  { icon: CheckCircle2, title: 'Healthy? It tells you', text: 'No treatment and no chemicals for a healthy leaf, just what to keep an eye on.' },
  { icon: HelpCircle, title: 'Not sure? A best guess', text: 'A clearly labelled best guess, questions that help narrow it down, and an AI second opinion from Gemini.' },
  { icon: Ban, title: 'Wrong photo? It says so', text: 'Blurred, too small, not a plant or a crop it does not know: it asks for a better photo instead of guessing.' },
];

const HONEST = [
  'It refuses to diagnose when the model is not sure enough, instead of always giving a label.',
  'Every advice line points to the extension document and page it came from.',
  'A chemical or dose appears only if the cited document contains it, with its CIB&RC registration status.',
  'Without Gemini it still works: you get the decision and the guide passages.',
  'English and Hindi. A research prototype: confirm with your local KVK before spraying.',
];

const DECISION_CHIP = {
  DISEASE_DETECTED: 'Disease found', HEALTHY: 'Healthy', UNCERTAIN: 'Not sure', OUT_OF_SCOPE: 'Out of scope',
  POOR_QUALITY: 'Poor photo', NOT_PLANT: 'Not a plant',
};

/* ------------------------------------------------------------------ sample slider */
const SampleSlider = ({ samples }) => {
  const track = useRef(null);
  const [paused, setPaused] = useState(false);
  const step = useCallback((dir) => {
    const el = track.current;
    if (!el) return;
    const card = el.querySelector('[data-card]');
    const w = card ? card.getBoundingClientRect().width + 20 : 320;
    const atEnd = el.scrollLeft + el.clientWidth >= el.scrollWidth - 8;
    if (dir > 0 && atEnd) el.scrollTo({ left: 0, behavior: 'smooth' });
    else el.scrollBy({ left: dir * w, behavior: 'smooth' });
  }, []);
  useEffect(() => {
    if (paused || samples.length < 2) return undefined;
    const id = setInterval(() => step(1), 3800);
    return () => clearInterval(id);
  }, [paused, samples.length, step]);

  return (
    <div onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
         onTouchStart={() => setPaused(true)}>
      <div className="mb-6 flex justify-end gap-2">
        <button type="button" aria-label="Previous sample" onClick={() => step(-1)}
                className="flex h-11 w-11 items-center justify-center rounded-full border border-white/15 text-white transition-colors hover:border-kv-lime hover:bg-kv-lime hover:text-kv-night">
          <ArrowLeft className="h-4 w-4" />
        </button>
        <button type="button" aria-label="Next sample" onClick={() => step(1)}
                className="flex h-11 w-11 items-center justify-center rounded-full bg-kv-lime text-kv-night transition-transform hover:scale-105">
          <ArrowRight className="h-4 w-4" />
        </button>
      </div>
      <motion.div ref={track} initial="hidden" whileInView="show" viewport={{ once: true, amount: 0.2 }}
                  variants={stagger(0.08)}
                  className="kv-no-scrollbar -mx-4 flex snap-x snap-mandatory gap-5 overflow-x-auto px-4 pb-2 sm:mx-0 sm:px-0">
        {samples.map((s) => (
          <motion.div key={s.id} variants={slideIn} data-card
                      className="w-[78%] flex-shrink-0 snap-start sm:w-[46%] lg:w-[31%] xl:w-[23.5%]">
            <Link to={`/crop-doctor?sample=${s.id}`} title={`${s.source || ''} · ${s.licence || ''}`}
                  className="group block overflow-hidden rounded-3xl border border-white/10 bg-kv-card">
              <div className="relative h-56 overflow-hidden">
                <img src={apiUrl(s.url)} alt={s.title} loading="lazy" className="kv-zoom" />
                <div className="absolute inset-0 bg-gradient-to-t from-kv-night/80 via-transparent to-transparent" />
                {s.decision_at_build && (
                  <span className="absolute left-3 top-3 rounded-full bg-kv-night/70 px-3 py-1 text-[11px] font-semibold text-kv-lime backdrop-blur">
                    {DECISION_CHIP[s.decision_at_build] || s.decision_at_build}
                  </span>
                )}
                <span className="absolute bottom-3 right-3 flex h-10 w-10 translate-y-3 items-center justify-center rounded-full bg-kv-lime text-kv-night opacity-0 transition-all duration-300 group-hover:translate-y-0 group-hover:opacity-100">
                  <ArrowUpRight className="h-4 w-4" />
                </span>
              </div>
              <div className="space-y-1 p-4">
                <div className="font-semibold leading-snug text-white">{s.title}</div>
                <div className="text-[11px] text-kv-dim">{s.source} · {s.licence}</div>
              </div>
            </Link>
          </motion.div>
        ))}
      </motion.div>
    </div>
  );
};

/* ------------------------------------------------------------------ page */
const Home = () => {
  const [samples, setSamples] = useState([]);
  const [supported, setSupported] = useState(null);
  useEffect(() => {
    getSamples().then((r) => setSamples(r?.samples || [])).catch(() => setSamples([]));
    getSupported().then(setSupported).catch(() => setSupported(null));
  }, []);

  const field = supported?.measured?.sets?.field_test;
  const stats = [
    { value: supported?.crops?.length ?? FALLBACK.crops, label: 'Crops covered', note: 'tomato, potato, maize, apple, grape and more' },
    { value: supported?.classes?.length ?? FALLBACK.classes, label: 'Diseases and healthy classes', note: 'one trained image model' },
    { value: field ? +(field.answered_accuracy * 100).toFixed(1) : FALLBACK.fieldAccuracy, decimals: 1, suffix: '%',
      label: 'Right when it answers', note: `on real field photos; it answers ${field ? (field.answered_coverage * 100).toFixed(1) : FALLBACK.fieldAnswered}% of them` },
    { value: KB.passages, label: 'Guide passages', note: `from ${KB.guides} extension documents` },
  ];

  return (
    <div className="overflow-hidden">
      {/* ── HERO ── */}
      <section className="relative flex min-h-[640px] items-end overflow-hidden h-[100svh]">
        <img src={PHOTOS.hero.src} alt={PHOTOS.hero.alt}
             className="absolute inset-0 h-full w-full animate-slow-zoom object-cover object-[50%_40%]" />
        <div className="kv-photo-shade absolute inset-0" />
        <div className="absolute inset-0 bg-gradient-to-r from-kv-night/60 via-kv-night/25 to-kv-night/80" />
        <div className="absolute inset-x-0 bottom-0 h-2/3 bg-gradient-to-t from-kv-night/90 to-transparent" />

        <div className="relative mx-auto grid w-full max-w-7xl grid-cols-1 items-end gap-10 px-4 pb-16 sm:px-6 lg:grid-cols-12 lg:px-8 lg:pb-24">
          <motion.div initial={{ opacity: 0, x: -40 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.9, duration: 0.8 }}
                      className="kv-glass hidden max-w-xs animate-float p-5 lg:col-span-4 lg:block">
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-kv-sage">On real field photos</div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="font-display text-4xl font-bold text-kv-lime">
                {field ? (field.answered_accuracy * 100).toFixed(1) : FALLBACK.fieldAccuracy}%
              </span>
              <span className="text-sm text-kv-mist">right when it answers</span>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-kv-sage">
              It answers only when sure enough, and otherwise says so.
            </p>
          </motion.div>

          <div className="space-y-6 lg:col-span-7 lg:col-start-6">
            <motion.span initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.3 }}
                         className="kv-kicker !border-white/20 !text-white/85">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-kv-lime" /> Research prototype for Indian farmers
            </motion.span>
            <h1 className="font-display text-[2.6rem] font-bold leading-[1.02] text-white sm:text-6xl lg:text-7xl">
              <WordsUp text="Check a sick leaf." delay={0.4} />{' '}
              <WordsUp text="Grow a healthier crop." delay={0.75} className="text-kv-lime" />
            </h1>
            <motion.p initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 1.1, duration: 0.7 }}
                      className="max-w-xl text-base leading-relaxed text-white/80 sm:text-lg">
              Upload a photo of one leaf. KisanVision tells you the most likely disease and what to do about it,
              with the extension guide it came from.
            </motion.p>
            <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 1.3, duration: 0.7 }}
                        className="flex flex-col gap-3 sm:flex-row sm:items-center">
              <Link to="/crop-doctor" className="btn-lime group !py-2 !pl-6 !pr-2 text-base">
                <span>Check a leaf</span>
                <span className="flex h-10 w-10 items-center justify-center rounded-full bg-kv-night text-kv-lime transition-transform duration-300 group-hover:rotate-45">
                  <ArrowUpRight className="h-5 w-5" />
                </span>
              </Link>
              <Link to="/crop-doctor?sample=field_tomato_potato_disease" className="btn-ghost">
                Try a sample photo <ArrowRight className="h-4 w-4" />
              </Link>
            </motion.div>
          </div>
        </div>

        <a href="#built-with" aria-label="Scroll down"
           className="absolute bottom-5 left-1/2 hidden -translate-x-1/2 text-white/60 transition-colors hover:text-kv-lime sm:block">
          <ChevronDown className="h-6 w-6 animate-bounce" />
        </a>
      </section>

      {/* ── BUILT WITH: sliding strip ── */}
      <section id="built-with" className="border-y border-white/10 bg-kv-deep py-6">
        <div className="kv-fade-x overflow-hidden">
          <div className="flex w-max animate-marquee gap-12 hover:[animation-play-state:paused]">
            {[...BUILT_WITH, ...BUILT_WITH].map(({ icon: Icon, name }, i) => (
              <div key={i} aria-hidden={i >= BUILT_WITH.length}
                   className="flex items-center gap-2.5 whitespace-nowrap text-white/70 transition-colors hover:text-kv-lime">
                <Icon className="h-5 w-5 text-kv-lime" />
                <span className="font-display text-lg font-semibold tracking-tight">{name}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── INNOVATING: photos + numbers ── */}
      <section className="mx-auto max-w-7xl px-4 py-24 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 gap-12 lg:grid-cols-12">
          <div className="space-y-10 lg:col-span-7">
            <Reveal>
              <span className="kv-kicker">Why KisanVision</span>
              <h2 className="kv-title mt-5 text-4xl sm:text-5xl lg:text-6xl">
                A first opinion <br className="hidden sm:block" />that knows <span className="text-kv-lime">when not to answer</span>
              </h2>
            </Reveal>
            <div className="grid grid-cols-2 gap-4 sm:gap-5">
              <Reveal from="left" className="group h-64 overflow-hidden rounded-3xl sm:h-80">
                <img src={PHOTOS.terraced.src} alt={PHOTOS.terraced.alt} loading="lazy" className="kv-zoom" />
              </Reveal>
              <Reveal from="left" delay={0.15} className="group mt-10 h-64 overflow-hidden rounded-3xl sm:h-80">
                <img src={PHOTOS.tomato.src} alt={PHOTOS.tomato.alt} loading="lazy" className="kv-zoom" />
              </Reveal>
            </div>
          </div>
          <motion.div className="flex flex-col justify-end divide-y divide-white/10 lg:col-span-5"
                      initial="hidden" whileInView="show" viewport={{ once: true, amount: 0.3 }} variants={stagger(0.15)}>
            {stats.map((s) => (
              <motion.div key={s.label} variants={slideIn} className="flex items-end justify-between gap-6 py-6">
                <div>
                  <div className="font-display text-5xl font-bold text-white sm:text-6xl">
                    <CountUp value={s.value} decimals={s.decimals || 0} suffix={s.suffix || ''} />
                  </div>
                  <div className="mt-1 text-sm font-semibold uppercase tracking-[0.14em] text-kv-lime">{s.label}</div>
                </div>
                <p className="max-w-[12rem] text-right text-xs leading-relaxed text-kv-sage">{s.note}</p>
              </motion.div>
            ))}
          </motion.div>
        </div>
      </section>

      {/* ── HOW IT WORKS ── */}
      <section id="how" className="scroll-mt-20 bg-kv-deep py-24">
        <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-12 px-4 sm:px-6 lg:grid-cols-2 lg:px-8">
          <Reveal from="left" className="group relative h-[28rem] overflow-hidden rounded-[2rem] sm:h-[34rem]">
            <img src={PHOTOS.paddy.src} alt={PHOTOS.paddy.alt} loading="lazy" className="kv-zoom" />
            <div className="absolute inset-0 bg-gradient-to-t from-kv-night/90 via-kv-night/10 to-transparent" />
            <div className="kv-glass absolute inset-x-5 bottom-5 p-5">
              <div className="flex items-center gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-full bg-kv-lime text-kv-night">
                  <ShieldCheck className="h-5 w-5" />
                </span>
                <div>
                  <div className="font-semibold text-white">Seven honest answers</div>
                  <div className="text-xs text-kv-sage">disease · healthy · not sure · out of scope · poor photo · not a plant · not an image</div>
                </div>
              </div>
            </div>
          </Reveal>
          <div className="space-y-8">
            <Reveal>
              <span className="kv-kicker">How it works</span>
              <h2 className="kv-title mt-5 text-4xl sm:text-5xl">Three steps from <span className="text-kv-lime">leaf</span> to <span className="text-kv-lime">action</span></h2>
            </Reveal>
            <motion.ol className="space-y-4" initial="hidden" whileInView="show" viewport={{ once: true, amount: 0.3 }}
                       variants={stagger(0.18)}>
              {STEPS.map(({ icon: Icon, title, text }, i) => (
                <motion.li key={title} variants={slideIn}
                           className="group flex gap-5 rounded-3xl border border-white/10 bg-kv-card/70 p-5 transition-colors hover:border-kv-lime/50">
                  <span className="font-display text-4xl font-bold text-white/15 transition-colors group-hover:text-kv-lime">0{i + 1}</span>
                  <div className="space-y-1.5">
                    <div className="flex items-center gap-2 text-lg font-semibold text-white">
                      <Icon className="h-5 w-5 text-kv-lime" /> {title}
                    </div>
                    <p className="text-sm leading-relaxed text-kv-sage">{text}</p>
                  </div>
                </motion.li>
              ))}
            </motion.ol>
          </div>
        </div>
      </section>

      {/* ── WHAT YOU GET ── */}
      <section className="mx-auto max-w-7xl px-4 py-24 sm:px-6 lg:px-8">
        <Reveal className="mb-12 flex flex-col justify-between gap-6 md:flex-row md:items-end">
          <div>
            <span className="kv-kicker">What you get</span>
            <h2 className="kv-title mt-5 text-4xl sm:text-5xl">An answer for <span className="text-kv-lime">every photo</span></h2>
          </div>
          <p className="max-w-md text-sm leading-relaxed text-kv-sage">
            Not every photo gets a diagnosis. Every photo gets an honest answer, and the next step to take.
          </p>
        </Reveal>
        <motion.div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4" initial="hidden" whileInView="show"
                    viewport={{ once: true, amount: 0.2 }} variants={stagger(0.12)}>
          {OUTCOMES.map(({ icon: Icon, title, text }) => (
            <motion.div key={title} variants={rise} whileHover={{ y: -8 }}
                        className="group relative overflow-hidden rounded-3xl border border-white/10 bg-gradient-to-b from-kv-moss to-kv-card p-6">
              <div className="absolute -right-10 -top-10 h-32 w-32 rounded-full bg-kv-lime/10 blur-2xl transition-all duration-500 group-hover:bg-kv-lime/25" />
              <span className="relative flex h-12 w-12 items-center justify-center rounded-2xl bg-kv-lime/15 text-kv-lime transition-colors group-hover:bg-kv-lime group-hover:text-kv-night">
                <Icon className="h-6 w-6" />
              </span>
              <h3 className="relative mt-6 text-xl font-semibold text-white">{title}</h3>
              <p className="relative mt-2 text-sm leading-relaxed text-kv-sage">{text}</p>
            </motion.div>
          ))}
        </motion.div>
      </section>

      {/* ── SAMPLES: sliding carousel ── */}
      <section id="samples" className="scroll-mt-20 bg-kv-deep py-24">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <Reveal className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
            <div>
              <span className="kv-kicker">Try it now</span>
              <h2 className="kv-title mt-5 text-4xl sm:text-5xl">Real field photos, <span className="text-kv-lime">real answers</span></h2>
              <p className="mt-4 max-w-xl text-sm leading-relaxed text-kv-sage">
                Each sample was picked to show one kind of answer. Click one to run it through the Crop Doctor.
              </p>
            </div>
          </Reveal>
          {samples.length > 0 ? (
            <div className="mt-2"><SampleSlider samples={samples} /></div>
          ) : (
            <Reveal className="mt-10 rounded-3xl border border-dashed border-white/15 p-10 text-center text-sm text-kv-sage">
              The sample photos load from the Crop Doctor server. Start it, or{' '}
              <Link to="/crop-doctor" className="font-semibold text-kv-lime underline">upload your own photo</Link>.
            </Reveal>
          )}
        </div>
      </section>

      {/* ── HONEST BY DESIGN ── */}
      <section className="mx-auto max-w-7xl px-4 py-24 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 items-center gap-12 lg:grid-cols-2">
          <div className="space-y-8">
            <Reveal>
              <span className="kv-kicker">Our commitment</span>
              <h2 className="kv-title mt-5 text-4xl sm:text-5xl">Honest <span className="text-kv-lime">by design</span></h2>
            </Reveal>
            <motion.ul className="space-y-3" initial="hidden" whileInView="show" viewport={{ once: true, amount: 0.3 }}
                       variants={stagger(0.1)}>
              {HONEST.map((h) => (
                <motion.li key={h} variants={slideIn} className="flex items-start gap-3 rounded-2xl border border-white/10 bg-kv-card/60 p-4 text-sm leading-relaxed text-kv-mist">
                  <CheckCircle2 className="mt-0.5 h-5 w-5 flex-shrink-0 text-kv-lime" /> <span>{h}</span>
                </motion.li>
              ))}
            </motion.ul>
          </div>
          <Reveal from="right" className="group relative h-[30rem] overflow-hidden rounded-[2rem]">
            <img src={PHOTOS.cotton.src} alt={PHOTOS.cotton.alt} loading="lazy" className="kv-zoom object-[55%_40%]" />
            <div className="absolute inset-0 bg-gradient-to-tr from-kv-night/80 via-transparent to-transparent" />
            <div className="kv-glass absolute bottom-6 left-6 max-w-xs p-5">
              <BookOpen className="h-6 w-6 text-kv-lime" />
              <p className="mt-3 text-sm leading-relaxed text-white">
                Advice comes from NIPHM AESA-based IPM packages and university fact sheets, never from the AI's memory.
              </p>
            </div>
          </Reveal>
        </div>
      </section>

      {/* ── CTA ── */}
      <section className="mx-auto max-w-7xl px-4 pb-24 sm:px-6 lg:px-8">
        <Reveal className="group relative overflow-hidden rounded-[2rem]">
          <img src={PHOTOS.sunrise.src} alt={PHOTOS.sunrise.alt} loading="lazy"
               className="absolute inset-0 h-full w-full object-cover transition-transform duration-[1.5s] ease-out group-hover:scale-105" />
          <div className="absolute inset-0 bg-gradient-to-r from-kv-night/90 via-kv-night/60 to-kv-night/20" />
          <div className="relative flex flex-col items-start gap-6 px-8 py-16 sm:px-14 sm:py-20">
            <h2 className="kv-title max-w-2xl text-4xl sm:text-5xl">Got a sick leaf? <span className="text-kv-lime">Check it now.</span></h2>
            <p className="max-w-lg text-sm leading-relaxed text-white/80">
              It takes a few seconds, works in English and Hindi, and shows where every piece of advice came from.
            </p>
            <Link to="/crop-doctor" className="btn-lime group/btn animate-pulse-ring text-base">
              Open the Crop Doctor <ArrowUpRight className="h-5 w-5 transition-transform group-hover/btn:translate-x-0.5 group-hover/btn:-translate-y-0.5" />
            </Link>
          </div>
        </Reveal>
      </section>
    </div>
  );
};

export default Home;
