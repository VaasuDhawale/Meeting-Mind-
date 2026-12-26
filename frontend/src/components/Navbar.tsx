import React, { useEffect, useState } from 'react';
import { Video, History, PlusCircle, PlayCircle, Moon, Sun } from 'lucide-react';
interface NavbarProps {
  activeTab: 'new' | 'history' | 'result';
  setActiveTab: (tab: 'new' | 'history' | 'result') => void;
  onRunDemo: () => void;
  isProcessing: boolean;
  backendStatus: 'connecting' | 'healthy' | 'offline';
  historyCount: number;
}
export const Navbar: React.FC<NavbarProps> = (props) => {
  const { activeTab, setActiveTab, onRunDemo, isProcessing, backendStatus, historyCount } = props;
  const [dark, setDark] = useState(() => localStorage.getItem('meetingmind-theme') === 'dark');
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    localStorage.setItem('meetingmind-theme', dark ? 'dark' : 'light');
  }, [dark]);
  const status = backendStatus === 'healthy' ? 'Connected' : backendStatus === 'connecting' ? 'Connecting' : 'Offline';
  return (
    <>
      <aside className="mm-sidebar">
        <button className="mm-brand" onClick={() => setActiveTab('new')}>
          <span className="mm-brand-icon"><Video size={20} /></span> MeetingMind
        </button>
        <p className="mm-nav-label">WORKSPACE</p>
        <nav aria-label="Workspace">
          <button className={activeTab === 'new' ? 'mm-nav active' : 'mm-nav'}
            onClick={() => setActiveTab('new')}>
            <PlusCircle size={17} /> New analysis
          </button>
          <button className={activeTab === 'history' ? 'mm-nav active' : 'mm-nav'}
            onClick={() => setActiveTab('history')}>
            <History size={17} /> History ({historyCount})
          </button>
        </nav>
      </aside>
      <header className="mm-topbar">
        <span>Workspace / {activeTab === 'new' ? 'New analysis' : activeTab === 'history' ? 'History' : 'Analysis'}</span>
        <div className="mm-actions">
          <span className={'mm-status ' + backendStatus}>{status}</span>
          <button className="mm-theme" onClick={() => setDark(!dark)} aria-label="Toggle theme">
            {dark ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          <button className="mm-demo" onClick={onRunDemo} disabled={isProcessing}>
            <PlayCircle size={16} /> Run demo
          </button>
        </div>
      </header>
    </>
  );
};
