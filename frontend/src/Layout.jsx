import React from 'react';
import { LayoutDashboard, UploadCloud, MessageSquare, Search, FileText } from 'lucide-react';
import { motion } from 'framer-motion';

const navItems = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'upload', label: 'Upload Documents', icon: UploadCloud },
  { id: 'chat', label: 'RAG Chat', icon: MessageSquare },
  { id: 'search', label: 'Semantic Search', icon: Search },
  { id: 'generator', label: 'Report Generator', icon: FileText },
];

export default function Layout({ children, currentView, setCurrentView }) {
  return (
    <div className="layout-container">
      <nav className="sidebar glass-panel">
        <div className="logo-container">
          <div className="logo-icon">✨</div>
          <h1 className="logo-text">NeuralRAG</h1>
        </div>
        <ul className="nav-list">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = currentView === item.id;
            return (
              <li key={item.id}>
                <button
                  className={`nav-button ${isActive ? 'active' : ''}`}
                  onClick={() => setCurrentView(item.id)}
                >
                  <Icon className="nav-icon" size={20} />
                  <span>{item.label}</span>
                  {isActive && (
                    <motion.div
                      layoutId="active-indicator"
                      className="active-indicator"
                      initial={false}
                      transition={{ type: "spring", stiffness: 300, damping: 30 }}
                    />
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </nav>
      <main className="main-content">
        <motion.div
          key={currentView}
          initial={{ opacity: 0, y: 20, filter: 'blur(10px)' }}
          animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
          exit={{ opacity: 0, y: -20, filter: 'blur(10px)' }}
          transition={{ duration: 0.4, ease: "easeOut" }}
          className="content-wrapper"
        >
          {children}
        </motion.div>
      </main>
    </div>
  );
}
