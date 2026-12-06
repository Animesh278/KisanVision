import React from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import Navbar from './components/Navbar';
import Footer from './components/Footer';

import Home from './pages/Home.jsx';
import CropDoctor from './pages/CropDoctor.jsx';

function App() {
  return (
    <Router>
      <div className="min-h-screen flex flex-col bg-[#FBF9F4] text-botanical-950 antialiased selection:bg-botanical-200 selection:text-botanical-950">
        <Navbar />
        <main className="flex-1">
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/crop-doctor" element={<CropDoctor />} />
            {/* Backward-compatible alias for legacy /disease route */}
            <Route path="/disease" element={<Navigate to="/crop-doctor" replace />} />
            {/* the RAG architecture and research pages were removed on 2026-12-06 (user request) */}
            <Route path="/how-it-works" element={<Navigate to="/" replace />} />
            <Route path="/about" element={<Navigate to="/" replace />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
        <Footer />
      </div>
    </Router>
  );
}

export default App;
