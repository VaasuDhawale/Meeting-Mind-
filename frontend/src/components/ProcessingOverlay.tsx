import type { AxiosProgressEvent } from 'axios';
import React from 'react';
import { Loader2, Clock } from 'lucide-react';

interface ProcessingOverlayProps {
  elapsedSeconds: number;
  uploadProgress?: AxiosProgressEvent | null;
  onCancel?: () => void;
}

export const ProcessingOverlay: React.FC<ProcessingOverlayProps> = ({ elapsedSeconds, uploadProgress, onCancel }) => {
  const minutes = Math.floor(elapsedSeconds / 60);
  const seconds = elapsedSeconds % 60;
  return (
    <div className="fixed inset-0 z-50 bg-slate-950/85 backdrop-blur-md flex items-center justify-center p-4" role="status">
      <div className="max-w-md w-full bg-slate-900 border border-slate-800 rounded-2xl p-6 text-center shadow-2xl">
        <Loader2 className="w-8 h-8 text-blue-400 animate-spin mx-auto mb-4" />
        <h2 className="text-xl font-semibold text-white">Analysis in progress</h2>
        <p className="mt-2 text-sm text-slate-300">Uploading or processing your recording. Detailed stage progress is not available yet.</p>
        {uploadProgress && <p className='mt-3 text-sm text-blue-300'>Transfer: {uploadProgress.progress == null ? `${Math.round(uploadProgress.loaded / 1048576)} MiB` : `${Math.round(uploadProgress.progress * 100)}%`}{uploadProgress.rate ? ` · ${(uploadProgress.rate / 1048576).toFixed(1)} MiB/s` : ''}{uploadProgress.estimated ? ` · ~${Math.ceil(uploadProgress.estimated)}s remaining` : ''}</p>}
        {onCancel && <div className="mt-4"><button type="button" onClick={onCancel} className="rounded-lg border border-slate-500 px-4 py-2 text-sm text-white hover:bg-slate-800">Stop request</button><p className="mt-2 text-xs text-slate-400">This stops the browser request. Server processing may continue if the upload has arrived.</p></div>}
        <div className="mt-4 flex items-center justify-center gap-2 text-sm text-slate-400">
          <Clock className="w-4 h-4" />
          <span>Elapsed: {minutes}:{String(seconds).padStart(2, '0')}</span>
        </div>
      </div>
    </div>
  );
};
