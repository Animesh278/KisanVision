import React from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, ArrowUpRight } from 'lucide-react';

const HowItWorks = () => {
  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-16 text-left">
      
      {/* ── 1. HEADER ────────────────────────────────────────────── */}
      <div className="border-b border-[#E7E0D2] pb-8 space-y-3">
        <div className="flex items-center gap-2 font-mono text-[10px] tracking-widest uppercase text-[#556B5B]">
          <span>SYSTEM ARCHITECTURE</span>
          <span>&bull;</span>
          <span>RAG PIPELINE SPECIFICATION</span>
        </div>
        <h1 className="font-editorial text-4xl sm:text-6xl font-normal text-botanical-950 tracking-tight">
          How KisanVision AI Works
        </h1>
        <p className="text-xs sm:text-sm text-[#4A5D50] max-w-2xl font-sans leading-relaxed">
          The image models decide; retrieval finds extension passages; the language model only explains, citing those passages. A research prototype.
        </p>
      </div>

      {/* ── 2. 4-STAGE PIPELINE CARDS ───────────────────────────── */}
      <div className="space-y-6">
        <div>
          <span className="font-mono text-[11px] tracking-wider uppercase text-[#6B7D70]">
            EXECUTION PIPELINE FLOW
          </span>
          <h2 className="font-editorial text-2xl sm:text-3xl text-botanical-950 font-normal">
            From Leaf Ingestion to Grounded Guidance
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-5">
          
          {/* Stage 1 */}
          <div className="p-5 rounded-lg bg-white border border-[#E7E0D2] space-y-3">
            <div className="flex items-center justify-between font-mono text-[10px]">
              <span className="text-[#788A7C]">STAGE 01</span>
              <span className="px-1.5 py-0.5 rounded bg-botanical-100 text-botanical-800 font-semibold">CV</span>
            </div>
            <h3 className="font-editorial text-xl text-botanical-950 font-medium">
              Vision Classification
            </h3>
            <p className="text-xs text-[#4A5D50] leading-relaxed">
              Photo checks (size, blur, exposure), a plant check, then an EfficientNet-B0 classifier over 38 crop&ndash;condition classes on a 224 &times; 224 centre crop. Below measured thresholds it answers uncertain or out of scope instead of guessing.
            </p>
            <div className="p-2 rounded bg-[#FAF7F0] border border-[#EAE3D5] font-mono text-[10px] text-botanical-900">
              Output: one of 7 decisions + model probabilities (not verified likelihoods)
            </div>
          </div>

          {/* Stage 2 */}
          <div className="p-5 rounded-lg bg-white border border-[#E7E0D2] space-y-3">
            <div className="flex items-center justify-between font-mono text-[10px]">
              <span className="text-[#788A7C]">STAGE 02</span>
              <span className="px-1.5 py-0.5 rounded bg-botanical-100 text-botanical-800 font-semibold">CAM</span>
            </div>
            <h3 className="font-editorial text-xl text-botanical-950 font-medium">
              Lesion Localization
            </h3>
            <p className="text-xs text-[#4A5D50] leading-relaxed">
              Grad-CAM shows which parts of the image most influenced the top class. It shows where the model looked, not where the disease is confirmed.
            </p>
            <div className="p-2 rounded bg-[#FAF7F0] border border-[#EAE3D5] font-mono text-[10px] text-botanical-900">
              Output: heat-map overlay on the model's view (no severity estimate)
            </div>
          </div>

          {/* Stage 3 */}
          <div className="p-5 rounded-lg bg-white border border-[#E7E0D2] space-y-3">
            <div className="flex items-center justify-between font-mono text-[10px]">
              <span className="text-[#788A7C]">STAGE 03</span>
              <span className="px-1.5 py-0.5 rounded bg-botanical-100 text-botanical-800 font-semibold">RAG</span>
            </div>
            <h3 className="font-editorial text-xl text-botanical-950 font-medium">
              Vector Retrieval
            </h3>
            <p className="text-xs text-[#4A5D50] leading-relaxed">
              BM25 keyword search and multilingual-e5 embeddings (FAISS) over 1,694 passages from 22 extension documents, fused by rank, filtered to the case's crop and condition. Too weak a match gives &ldquo;insufficient evidence&rdquo;.
            </p>
            <div className="p-2 rounded bg-[#FAF7F0] border border-[#EAE3D5] font-mono text-[10px] text-botanical-900">
              Output: up to 3 passages with document, page and link
            </div>
          </div>

          {/* Stage 4 */}
          <div className="p-5 rounded-lg bg-white border border-[#E7E0D2] space-y-3">
            <div className="flex items-center justify-between font-mono text-[10px]">
              <span className="text-[#788A7C]">STAGE 04</span>
              <span className="px-1.5 py-0.5 rounded bg-botanical-900 text-paper-50 font-semibold">LLM</span>
            </div>
            <h3 className="font-editorial text-xl text-botanical-950 font-medium">
              Grounded Explanation
            </h3>
            <p className="text-xs text-[#4A5D50] leading-relaxed">
              Gemini (3.6 Flash by default) explains the decision from the passages only. The server drops uncited statements and any chemical or dose absent from the cited text; if Gemini fails, the page says so and still shows the decision and passages.
            </p>
            <div className="p-2 rounded bg-[#FAF7F0] border border-[#EAE3D5] font-mono text-[10px] text-botanical-900">
              Output: validated assessment + validation report + follow-up answers
            </div>
          </div>

        </div>
      </div>

      {/* ── 3. TECHNICAL COMPARISON TABLE ───────────────────────── */}
      <div className="rounded-xl overflow-hidden border border-[#E0D7C5] bg-white shadow-xs">
        <div className="p-6 sm:p-8 bg-[#0A1B12] text-white border-b border-[#1A3827]">
          <h2 className="font-editorial text-2xl sm:text-3xl font-normal text-[#FAF7F0]">
            Technical Comparison: Raw LLM vs. KisanVision Grounded RAG
          </h2>
          <p className="text-xs text-[#95ADA0] mt-1 font-mono">
            EVALUATION MATRIX: GENERAL-PURPOSE CHATBOT VS. DOMAIN-SPECIFIC AGRONOMIC RAG
          </p>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E7E0D2] bg-[#F7F3EA] font-mono text-[10px] uppercase tracking-wider text-[#556B5B]">
                <th className="p-4 font-semibold">Evaluation Vector</th>
                <th className="p-4 font-semibold text-[#8F3E10]">Generic Chatbot (Unassisted LLM)</th>
                <th className="p-4 font-semibold text-botanical-900 bg-botanical-50">KisanVision AI (Grounded RAG)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E7E0D2] text-[#334639]">
              <tr>
                <td className="p-4 font-mono font-medium text-botanical-950">Visual Diagnosis</td>
                <td className="p-4 text-[#667A6C]">Superficial multimodal captioning without trained agronomic priors</td>
                <td className="p-4 font-medium text-botanical-950 bg-botanical-50/50">EfficientNet-B0 trained on 38 classes, with measured abstention thresholds</td>
              </tr>
              <tr>
                <td className="p-4 font-mono font-medium text-botanical-950">Evidence Grounding</td>
                <td className="p-4 text-[#667A6C]">Probabilistic hallucinations from uncurated web training data</td>
                <td className="p-4 font-medium text-botanical-950 bg-botanical-50/50">Retrieval only from 22 extension documents: 13 NIPHM (Government of India) IPM packages, 9 university / CABI sheets</td>
              </tr>
              <tr>
                <td className="p-4 font-mono font-medium text-botanical-950">Traceability &amp; Citations</td>
                <td className="p-4 text-[#667A6C]">Fabricated URLs, missing document codes, or vague generic claims</td>
                <td className="p-4 font-medium text-botanical-950 bg-botanical-50/50">Document, publisher, page and link, built by the server from the retrieved passages</td>
              </tr>
              <tr>
                <td className="p-4 font-mono font-medium text-botanical-950">Chemical Safety</td>
                <td className="p-4 text-[#667A6C]">Risk of suggesting banned or excessive pesticide concentrations</td>
                <td className="p-4 font-medium text-botanical-950 bg-botanical-50/50">A chemical or dose is shown only if the cited passage contains it; CIB&amp;RC registration noted</td>
              </tr>
              <tr>
                <td className="p-4 font-mono font-medium text-botanical-950">Output Validation</td>
                <td className="p-4 text-[#667A6C]">Unstructured natural text prone to unpredictable formatting</td>
                <td className="p-4 font-medium text-botanical-950 bg-botanical-50/50">JSON schema output, validated on the server; invalid output is not shown</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      {/* ── 4. DOCUMENTATION CODE INSPECTION ───────────────────── */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-8 items-center border-t border-[#E7E0D2] pt-12">
        
        <div className="md:col-span-6 space-y-4">
          <div className="font-mono text-[10px] tracking-widest uppercase text-[#556B5B]">
            DOCUMENT INGESTION &amp; EMBEDDINGS
          </div>
          <h2 className="font-editorial text-3xl sm:text-4xl text-botanical-950 font-normal">
            The Agricultural Extension Corpus
          </h2>
          <p className="text-xs sm:text-sm text-[#4A5D50] leading-relaxed">
            13 AESA-based IPM packages from NIPHM (National Institute of Plant Health Management, Hyderabad), plus 9 US university and CABI extension sheets for 7 diseases and blueberry that NIPHM does not cover, split into 1,694 passages with page numbers. Product names and doses in the non-Indian sheets are not Indian recommendations; every named chemical is checked against the CIB&amp;RC registration list.
          </p>
          <ul className="space-y-2 text-xs text-[#3E5244]">
            <li className="flex items-center gap-2">
              <CheckCircle2 className="w-3.5 h-3.5 text-botanical-700 flex-shrink-0" />
              <span>Hierarchical chunking by disease etiology, symptoms, and IPM controls</span>
            </li>
            <li className="flex items-center gap-2">
              <CheckCircle2 className="w-3.5 h-3.5 text-botanical-700 flex-shrink-0" />
              <span>384-dimensional multilingual-e5-small embeddings (FAISS) + BM25</span>
            </li>
            <li className="flex items-center gap-2">
              <CheckCircle2 className="w-3.5 h-3.5 text-botanical-700 flex-shrink-0" />
              <span>Runs offline: retrieval needs no API key</span>
            </li>
          </ul>

          <div className="pt-2">
            <Link
              to="/crop-doctor"
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-md bg-botanical-950 text-paper-50 font-mono text-xs border border-botanical-800 hover:bg-botanical-900 transition-colors"
            >
              <span>Test Live in Crop Doctor</span>
              <ArrowUpRight className="w-3.5 h-3.5 text-botanical-300" />
            </Link>
          </div>
        </div>

        <div className="md:col-span-6 p-5 rounded-lg bg-[#0A1B12] text-[#F3EFE6] font-mono text-xs space-y-3 overflow-x-auto border border-[#1A3827]">
          <div className="flex items-center justify-between text-[#8BA594] pb-2 border-b border-[#1E4330] text-[10px]">
            <span>smart_system/rag (simplified)</span>
            <span>BM25 + e5, rank fusion</span>
          </div>
          <pre className="text-[#7EE7A6] leading-relaxed text-[11px]">
{`# 1. Hybrid search, filtered to the case's crop and label
res = retriever.search(query, crop=crop, labels=[label], k=3)
#    BM25 + multilingual-e5 (FAISS), reciprocal rank fusion;
#    below the minimum score -> INSUFFICIENT_EVIDENCE

# 2. Gemini writes JSON that must match the schema
out, meta = gemini.generate(SYSTEM, prompt, schema=AssessmentLLM)
#    gemini-3.6-flash, timeout 30 s; reply cache + fallback model

# 3. Server-side checks before anything is shown
assessment = validate(out, evidence)
#    uncited or wrongly cited statements dropped; chemicals and
#    doses must appear in the cited passage; report returned
`}
          </pre>
        </div>

      </div>

    </div>
  );
};

export default HowItWorks;
