import React, { useEffect, useState } from 'react';
import { CheckCircle2, CircleAlert, Loader2, Mail } from 'lucide-react';
import type { AutomationResult } from '../types';
import { getSession, isAutomationOn, sendToN8n } from '../api';

const STATUS = {
  disabled: {
    icon: <Mail className="w-4 h-4 flex-shrink-0" />,
    label: 'not sent.',
    details: 'It was off when this meeting was analyzed.',
  },
  pending: {
    icon: <Loader2 className="w-4 h-4 flex-shrink-0 animate-spin text-blue-500" />,
    label: 'sending...',
    details: '',
  },
  sent: {
    icon: <CheckCircle2 className="w-4 h-4 flex-shrink-0 text-emerald-500" />,
    label: 'sent.',
    details: 'n8n received this meeting. Participants only get an email once the reviewer approves.',
  },
  failed: {
    icon: <CircleAlert className="w-4 h-4 flex-shrink-0 text-rose-500" />,
    label: 'failed.',
    details: '',
  },
};

const BUTTON = 'px-3 py-1.5 rounded-lg font-semibold border transition-all cursor-pointer';
const PLAIN_BUTTON = `${BUTTON} bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700`;

/** Shows whether n8n received the meeting. Shows nothing while the automation is off. */
export const AutomationStatus: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const [result, setResult] = useState<AutomationResult | null>(null);
  const [isAsking, setIsAsking] = useState(false);
  const status = result?.automation_status;

  useEffect(() => {
    isAutomationOn()
      .then((isOn) => (isOn ? getSession(sessionId) : null))
      .then(setResult)
      .catch(() => {});
  }, [sessionId]);

  // The backend sends the meeting after it has answered the analysis, so the result comes later
  useEffect(() => {
    if (status !== 'pending') return;
    const timer = setInterval(() => {
      getSession(sessionId).then(setResult).catch(() => {});
    }, 2000);
    return () => clearInterval(timer);
  }, [sessionId, status]);

  const send = async () => {
    setIsAsking(false);
    setResult({ automation_status: 'pending' });
    try {
      setResult(await sendToN8n(sessionId));
    } catch (err: any) {
      const error = err.response?.data?.detail || err.message;
      setResult({ automation_status: 'failed', automation_error: error });
    }
  };

  if (!result || !status) return null;
  const { icon, label, details } = STATUS[status];

  return (
    <div className="mt-5 p-3 rounded-xl bg-slate-950/80 border border-slate-800/80 text-xs text-slate-400 flex flex-wrap items-center justify-between gap-3">
      <p role="status" className="flex-1 min-w-64 flex items-center gap-2">
        {icon}
        <span>
          <span className="font-semibold text-slate-200">Email automation: {label}</span>{' '}
          {result.automation_error || details}
        </span>
      </p>

      {isAsking && (
        <div className="w-full flex flex-wrap items-center gap-2">
          <span className="font-semibold text-slate-200">
            If n8n already received this meeting, the reviewer gets a second email.
          </span>
          <button onClick={send} className={`${BUTTON} bg-amber-400 hover:bg-amber-300 text-black border-amber-400`}>
            Send anyway
          </button>
          <button onClick={() => setIsAsking(false)} className={PLAIN_BUTTON}>
            Cancel
          </button>
        </div>
      )}
      {!isAsking && status !== 'pending' && (
        <button onClick={status === 'disabled' ? send : () => setIsAsking(true)} className={PLAIN_BUTTON}>
          {status === 'disabled' ? 'Send to n8n' : 'Send again'}
        </button>
      )}
    </div>
  );
};
