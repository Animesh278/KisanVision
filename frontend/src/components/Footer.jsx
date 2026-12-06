import React from 'react';
import { Link } from 'react-router-dom';
import { Stethoscope, ShieldAlert } from 'lucide-react';

// Simplified on 2026-12-06 (user request: less clutter; the RAG architecture and research pages were removed).
const Footer = () => (
  <footer className="bg-[#FAF7F0] border-t border-[#E7E0D2] mt-auto">
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-md bg-botanical-950 flex items-center justify-center border border-botanical-800">
            <Stethoscope className="w-4 h-4 stroke-[1.8] text-botanical-300" />
          </div>
          <span className="font-editorial text-xl text-botanical-950">KisanVision</span>
        </div>
        <nav className="flex gap-5 text-xs">
          <Link to="/" className="text-[#2D3F33] hover:text-botanical-950">Home</Link>
          <Link to="/crop-doctor" className="text-[#2D3F33] hover:text-botanical-950 font-medium">Crop Doctor</Link>
        </nav>
      </div>
      <div className="p-3 rounded-md bg-[#FEF8F0] border border-[#EEDCC4] text-[11px] text-[#5C3D18] leading-relaxed flex items-start gap-2.5">
        <ShieldAlert className="w-4 h-4 text-[#A85A18] flex-shrink-0 mt-0.5" />
        <span>
          Research prototype. Results are model guesses, not verified diagnoses. Before spraying anything, check with
          your local KVK or agriculture officer and follow the product label.
        </span>
      </div>
      <div className="text-[11px] text-[#697B6E]">&copy; {new Date().getFullYear()} KisanVision</div>
    </div>
  </footer>
);

export default Footer;
