import React, { useState, useEffect } from 'react';
import { Database, FileText, Activity } from 'lucide-react';
import { motion } from 'framer-motion';

export default function Dashboard() {
  const [stats, setStats] = useState({ total_documents: 0, total_chunks: 0, status: 'Active' });

  useEffect(() => {
    fetch('/api/stats')
      .then(res => res.json())
      .then(data => setStats(data))
      .catch(err => console.error(err));
  }, []);

  return (
    <div>
      <div className="view-header">
        <h2 className="view-title">Dashboard</h2>
        <p className="view-subtitle">Overview of your knowledge base.</p>
      </div>
      
      <div className="stats-grid">
        <motion.div className="stat-card glass-panel" whileHover={{ y: -5 }}>
          <div className="stat-icon"><FileText size={28} /></div>
          <div className="stat-info">
            <h3>Documents</h3>
            <p>{stats.total_documents || 0}</p>
          </div>
        </motion.div>
        
        <motion.div className="stat-card glass-panel" whileHover={{ y: -5 }}>
          <div className="stat-icon"><Database size={28} /></div>
          <div className="stat-info">
            <h3>Chunks</h3>
            <p>{stats.total_chunks || 0}</p>
          </div>
        </motion.div>

        <motion.div className="stat-card glass-panel" whileHover={{ y: -5 }}>
          <div className="stat-icon"><Activity size={28} /></div>
          <div className="stat-info">
            <h3>System Status</h3>
            <p style={{ color: 'var(--success)', fontSize: '20px' }}>{stats.status || 'Active'}</p>
          </div>
        </motion.div>
      </div>
    </div>
  );
}
