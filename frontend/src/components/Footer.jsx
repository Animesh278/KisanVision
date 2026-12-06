import React from 'react';
import { Link } from 'react-router-dom';
import { Sprout, ShieldAlert, ArrowUpRight } from 'lucide-react';
import { PHOTOS } from '../content/photos';
import { Reveal } from './Motion';

// 2026-12-06 redesign. Keeps the safety note, and credits the Commons photos (CC BY / CC BY-SA need attribution).
const Footer = () => (
  <footer className="relative mt-auto overflow-hidden border-t border-white/10 bg-kv-night">
    <div className="pointer-events-none absolute -top-40 left-1/2 h-80 w-[60rem] -translate-x-1/2 rounded-full bg-kv-lime/10 blur-3xl" />
    <div className="relative mx-auto max-w-7xl space-y-10 px-4 py-14 sm:px-6 lg:px-8">
      <Reveal className="grid grid-cols-1 gap-10 md:grid-cols-12">
        <div className="space-y-4 md:col-span-5">
          <Link to="/" className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-full bg-kv-lime text-kv-night">
              <Sprout className="h-5 w-5" />
            </span>
            <span className="font-display text-2xl font-bold text-white">Kisan<span className="text-kv-lime">Vision</span></span>
          </Link>
          <p className="max-w-sm text-sm leading-relaxed text-kv-sage">
            A leaf-disease check for farmers: a trained image model that knows when not to answer, with advice from
            government and university extension guides.
          </p>
          <Link to="/crop-doctor" className="btn-lime group">
            Check a leaf <ArrowUpRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
          </Link>
        </div>
        <div className="grid grid-cols-2 gap-8 md:col-span-7 md:grid-cols-3">
          <div className="space-y-3 text-sm">
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-kv-dim">Pages</div>
            <Link to="/" className="block text-kv-mist transition-colors hover:text-kv-lime">Home</Link>
            <Link to="/#how" className="block text-kv-mist transition-colors hover:text-kv-lime">How it works</Link>
            <Link to="/crop-doctor" className="block text-kv-mist transition-colors hover:text-kv-lime">Crop Doctor</Link>
          </div>
          <div className="col-span-1 space-y-3 text-sm md:col-span-2">
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-kv-dim">Before you spray</div>
            <p className="flex items-start gap-2.5 leading-relaxed text-kv-sage">
              <ShieldAlert className="mt-0.5 h-4 w-4 flex-shrink-0 text-kv-lime" />
              <span>
                Research prototype. Results are model guesses, not verified diagnoses. Check with your local KVK or
                agriculture officer and follow the product label.
              </span>
            </p>
          </div>
        </div>
      </Reveal>

      <div className="space-y-2 border-t border-white/10 pt-6 text-[11px] leading-relaxed text-kv-dim" data-testid="photo-credits">
        <div>
          Photos from Wikimedia Commons:{' '}
          {Object.values(PHOTOS).map((p, i, all) => (
            <span key={p.src}>
              <a href={p.source} target="_blank" rel="noopener noreferrer" className="underline decoration-white/20 hover:text-kv-lime">
                {p.alt}
              </a>{' '}
              by {p.author} (<a href={p.licenceUrl} target="_blank" rel="noopener noreferrer" className="hover:text-kv-lime">{p.licence}</a>)
              {i < all.length - 1 ? '; ' : '.'}
            </span>
          ))}{' '}
          Sample leaf photos: PlantDoc (CC BY 4.0) and COCO, credited on each sample.
        </div>
        <div>&copy; {new Date().getFullYear()} KisanVision · code under the MIT License</div>
      </div>
    </div>
  </footer>
);

export default Footer;
