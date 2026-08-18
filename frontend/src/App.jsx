import React, { useState } from 'react';
import Layout from './Layout';
import Dashboard from './Dashboard';
import Upload from './Upload';
import Chat from './Chat';
import Search from './Search';
import Generator from './Generator';

function App() {
  const [currentView, setCurrentView] = useState('dashboard');

  const renderView = () => {
    switch (currentView) {
      case 'dashboard': return <Dashboard />;
      case 'upload': return <Upload />;
      case 'chat': return <Chat />;
      case 'search': return <Search />;
      case 'generator': return <Generator />;
      default: return <Dashboard />;
    }
  };

  return (
    <Layout currentView={currentView} setCurrentView={setCurrentView}>
      {renderView()}
    </Layout>
  );
}

export default App;
