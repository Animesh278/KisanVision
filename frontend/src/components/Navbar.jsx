import React, { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { Sprout, Menu, X, ArrowUpRight } from 'lucide-react';
import LanguageSwitcher from './LanguageSwitcher';

// 2026-12-06 redesign: transparent over the photo hero, a blurred dark bar once the page scrolls.
const NAV_LINKS = [
  { name: 'Home', path: '/' },
  { name: 'How it works', path: '/#how' },
  { name: 'Samples', path: '/#samples' },
  { name: 'Crop Doctor', path: '/crop-doctor' },
];

const Navbar = () => {
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const location = useLocation();

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);
  useEffect(() => setOpen(false), [location.pathname, location.hash]);

  const isActive = (path) => {
    const [p, hash] = path.split('#');
    if (hash) return location.pathname === '/' && location.hash === `#${hash}`;
    if (p === '/') return location.pathname === '/' && !location.hash;
    return location.pathname.startsWith(p);
  };

  return (
    <motion.header
      initial={{ y: -90, opacity: 0 }} animate={{ y: 0, opacity: 1 }}
      transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
      className={`fixed inset-x-0 top-0 z-50 transition-colors duration-500 ${
        scrolled || open ? 'bg-kv-night/85 backdrop-blur-xl border-b border-white/10' : 'bg-transparent border-b border-transparent'}`}>
      <div className="mx-auto flex h-[72px] max-w-7xl items-center justify-between px-4 sm:px-6 lg:px-8">
        <Link to="/" className="group flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-full bg-kv-lime text-kv-night transition-transform duration-500 group-hover:rotate-[20deg]">
            <Sprout className="h-5 w-5" />
          </span>
          <span className="font-display text-xl font-bold tracking-tight text-white">
            Kisan<span className="text-kv-lime">Vision</span>
          </span>
        </Link>

        <nav className="hidden items-center gap-1 rounded-full border border-white/10 bg-white/5 p-1 backdrop-blur-md md:flex">
          {NAV_LINKS.map((l) => {
            const active = isActive(l.path);
            return (
              <Link key={l.path} to={l.path}
                    className={`relative rounded-full px-4 py-1.5 text-[13px] font-medium transition-colors ${
                      active ? 'text-kv-night' : 'text-white/80 hover:text-white'}`}>
                {active && (
                  <motion.span layoutId="nav-pill" className="absolute inset-0 rounded-full bg-kv-lime"
                               transition={{ type: 'spring', stiffness: 380, damping: 32 }} />
                )}
                <span className="relative">{l.name}</span>
              </Link>
            );
          })}
        </nav>

        <div className="hidden items-center gap-3 md:flex">
          <LanguageSwitcher />
          <Link to="/crop-doctor" className="btn-lime !px-5 !py-2.5 group">
            <span>Check a leaf</span>
            <ArrowUpRight className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
          </Link>
        </div>

        <div className="flex items-center gap-2 md:hidden">
          <LanguageSwitcher />
          <button onClick={() => setOpen(!open)} aria-label="Toggle navigation menu"
                  className="rounded-full border border-white/15 bg-white/5 p-2 text-white">
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      <AnimatePresence>
        {open && (
          <motion.nav initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }}
                      exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.35 }}
                      className="overflow-hidden border-t border-white/10 md:hidden">
            <div className="space-y-1 px-4 pb-6 pt-3">
              {NAV_LINKS.map((l, i) => (
                <motion.div key={l.path} initial={{ x: -24, opacity: 0 }} animate={{ x: 0, opacity: 1 }}
                            transition={{ delay: 0.05 * i }}>
                  <Link to={l.path}
                        className={`block rounded-xl px-4 py-3 text-sm font-medium ${
                          isActive(l.path) ? 'bg-kv-lime text-kv-night' : 'text-white/85 hover:bg-white/5'}`}>
                    {l.name}
                  </Link>
                </motion.div>
              ))}
              <Link to="/crop-doctor" className="btn-lime mt-3 w-full">
                <span>Check a leaf</span><ArrowUpRight className="h-4 w-4" />
              </Link>
            </div>
          </motion.nav>
        )}
      </AnimatePresence>
    </motion.header>
  );
};

export default Navbar;
