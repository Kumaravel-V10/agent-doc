import React, { useState } from 'react';
import { Search as SearchIcon } from 'lucide-react';
import { motion } from 'framer-motion';

export default function Search() {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);

  const handleSearch = async () => {
    if (!query) return;
    try {
      const res = await fetch('/api/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query, mode: 'hybrid', top_k: 5 })
      });
      const data = await res.json();
      setResults(data.results || data);
    } catch (err) {
      console.error(err);
    }
  };

  return (
    <div>
      <div className="view-header">
        <h2 className="view-title">Semantic Search</h2>
        <p className="view-subtitle">Search through your documents contextually.</p>
      </div>

      <div className="card glass-panel" style={{ marginBottom: '24px' }}>
        <div style={{ display: 'flex', gap: '12px' }}>
          <input 
            type="text" 
            className="input-field" 
            placeholder="Enter search query..." 
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyPress={(e) => e.key === 'Enter' && handleSearch()}
          />
          <button className="btn btn-primary" onClick={handleSearch}>
            <SearchIcon size={20} /> Search
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
        {Array.isArray(results) && results.map((result, i) => (
          <motion.div 
            key={i} 
            className="card glass-panel"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.05 }}
          >
            <p style={{ color: 'var(--text-secondary)', fontSize: '14px', marginBottom: '8px' }}>
              Score: {result.score ? result.score.toFixed(3) : 'N/A'}
            </p>
            <p>{result.text || result.content || JSON.stringify(result)}</p>
          </motion.div>
        ))}
      </div>
    </div>
  );
}
