import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiUrl, getSamples } from '../api/client';
import { Stethoscope, ArrowUpRight, ArrowRight, Camera, ScanSearch, ClipboardList } from 'lucide-react';

// Home page sample cards come from the API's /samples list (field photos with recorded sources), in this order.
// Simplified on 2026-12-06 (user request: less clutter).
const HOME_SAMPLES = ['field_tomato_potato_disease', 'field_uncertain', 'field_healthy', 'person'];

const STEPS = [
  { icon: Camera, title: 'Take a photo', text: 'One leaf, close up, in daylight. Or pick a sample photo.' },
  { icon: ScanSearch, title: 'Get the likely problem', text: 'Our trained model checks 38 diseases on 14 crops. If it is not sure, an AI second opinion looks at the photo too.' },
  { icon: ClipboardList, title: 'See what to do', text: 'Advice taken from government and university extension guides, with the source shown.' },
];

const Home = () => {
  const [samples, setSamples] = useState([]);
  useEffect(() => {
    getSamples()
      .then((r) => {
        const list = r?.samples || [];
        setSamples(HOME_SAMPLES.map((id) => list.find((s) => s.id === id)).filter(Boolean));
      })
      .catch(() => setSamples([]));
  }, []);

  return (
    <div className="space-y-16 pb-16">
      {/* ── Hero ── */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-10 sm:pt-14">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 items-center">
          <div className="lg:col-span-7 space-y-6 text-left">
            <h1 className="font-editorial text-5xl sm:text-6xl font-normal text-botanical-950 tracking-tight leading-[1.05]">
              Check a sick leaf in seconds.
            </h1>
            <p className="text-base sm:text-lg text-[#3E5244] leading-relaxed max-w-xl">
              Upload a photo of one leaf. KisanVision tells you the most likely disease and what to do about it.
              It is a research prototype: confirm with your local KVK before spraying.
            </p>
            <div className="flex flex-col sm:flex-row gap-3">
              <Link to="/crop-doctor"
                    className="inline-flex items-center justify-center gap-2.5 px-7 py-3.5 rounded-md bg-botanical-950 text-paper-50 font-medium text-sm border border-botanical-800 hover:bg-botanical-900 transition-all shadow-sm">
                <Stethoscope className="w-4 h-4 text-botanical-300" />
                <span>Check a leaf</span>
                <ArrowUpRight className="w-4 h-4 text-botanical-400" />
              </Link>
              <Link to="/crop-doctor?sample=field_tomato_potato_disease"
                    className="inline-flex items-center justify-center gap-2 px-5 py-3.5 rounded-md bg-[#FAF7F0] text-botanical-900 font-medium text-sm border border-[#E0D7C5] hover:bg-[#F2ECE0] transition-all">
                <span>Try a sample photo</span>
                <ArrowRight className="w-4 h-4 text-[#556B5B]" />
              </Link>
            </div>
          </div>
          <div className="lg:col-span-5">
            <div className="rounded-xl overflow-hidden border border-[#DFD6C4] bg-[#10241A] aspect-[4/3] shadow-sm">
              <img src="/hero_botanical.jpg" alt="Crop leaves" className="w-full h-full object-cover" />
            </div>
          </div>
        </div>
      </section>

      {/* ── How it works, in three steps ── */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {STEPS.map(({ icon: Icon, title, text }, i) => (
            <div key={title} className="p-6 rounded-xl bg-white border border-[#E7E0D2] space-y-3 text-left">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-md bg-botanical-50 border border-botanical-200 flex items-center justify-center">
                  <Icon className="w-4 h-4 text-botanical-700" />
                </div>
                <span className="font-mono text-[11px] text-[#788A7C]">STEP {i + 1}</span>
              </div>
              <h3 className="font-editorial text-2xl text-botanical-950">{title}</h3>
              <p className="text-sm text-[#4A5D50] leading-relaxed">{text}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ── Sample photos ── */}
      {samples.length > 0 && (
        <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-end justify-between gap-4 mb-5 text-left">
            <h2 className="font-editorial text-3xl text-botanical-950">Try a sample photo</h2>
            <Link to="/crop-doctor" className="text-xs font-mono text-botanical-900 hover:text-botanical-700 flex items-center gap-1.5">
              <span>Upload your own</span><ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            {samples.map((s) => (
              <Link key={s.id} to={`/crop-doctor?sample=${s.id}`} title={`${s.source || ''} · ${s.licence || ''}`}
                    className="p-3 rounded-xl bg-white border border-[#E7E0D2] hover:border-botanical-400 transition-all text-left">
                <div className="h-36 rounded-lg overflow-hidden bg-[#F4EFE6] mb-2.5">
                  <img src={apiUrl(s.url)} alt={s.title} className="w-full h-full object-cover" />
                </div>
                <div className="font-editorial text-base text-botanical-950 leading-snug">{s.title}</div>
                <div className="font-mono text-[10px] text-[#758778] mt-1">{s.licence}</div>
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};

export default Home;
