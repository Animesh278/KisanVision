import { useState, useRef, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { Globe } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";

const LANGUAGES = [
  { code: "en", label: "English", native: "EN" },
  { code: "hi", label: "हिंदी", native: "HI" },
];

const LanguageSwitcher = () => {
  const { i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  // close the dropdown on an outside click
  useEffect(() => {
    const handler = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const changeLanguage = (code) => {
    i18n.changeLanguage(code);
    localStorage.setItem("lang", code);
    setOpen(false);
  };

  const active = LANGUAGES.find((l) => l.code === i18n.language) || LANGUAGES[0];

  return (
    <div ref={ref} className="relative z-50">
      <button onClick={() => setOpen((o) => !o)}
              className="flex items-center gap-1.5 rounded-full border border-white/15 bg-white/5 px-3 py-2 text-[11px] font-semibold tracking-wider text-white backdrop-blur-md transition-colors hover:border-kv-lime hover:text-kv-lime">
        <Globe className="h-3.5 w-3.5" />
        <span>{active.native}</span>
      </button>

      <AnimatePresence>
        {open && (
          <motion.div initial={{ opacity: 0, y: -6, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, y: -6, scale: 0.97 }} transition={{ duration: 0.15 }}
                      className="absolute right-0 z-50 mt-2 w-36 overflow-hidden rounded-xl border border-white/10 bg-kv-forest py-1 shadow-2xl">
            {LANGUAGES.map((lang) => {
              const isActive = i18n.language === lang.code;
              return (
                <button key={lang.code} onClick={() => changeLanguage(lang.code)}
                        className={`flex w-full items-center justify-between px-3.5 py-2 text-xs transition-colors ${
                          isActive ? "bg-white/5 font-semibold text-kv-lime" : "text-kv-mist hover:bg-white/5"}`}>
                  <span>{lang.label}</span>
                  {isActive && <span className="h-1.5 w-1.5 rounded-full bg-kv-lime" />}
                </button>
              );
            })}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};

export default LanguageSwitcher;
