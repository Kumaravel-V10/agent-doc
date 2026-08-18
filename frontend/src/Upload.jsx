import React, { useState, useCallback } from 'react';
import { UploadCloud, CheckCircle, Loader2 } from 'lucide-react';
import { motion } from 'framer-motion';

export default function Upload() {
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [status, setStatus] = useState(null);

  const handleDrag = useCallback((e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === "dragenter" || e.type === "dragover") {
      setDragActive(true);
    } else if (e.type === "dragleave") {
      setDragActive(false);
    }
  }, []);

  const handleDrop = useCallback((e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      handleFiles(e.dataTransfer.files);
    }
  }, []);

  const handleFiles = async (files) => {
    setUploading(true);
    setStatus('Uploading...');
    const formData = new FormData();
    for (let i = 0; i < files.length; i++) {
      formData.append('files', files[i]); // Note: backend expects 'file' or 'files'? prompt says POST /api/upload (multipart/form-data)
    }

    try {
      const res = await fetch('/api/upload', {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      if (data.doc_id) {
        pollStatus(data.doc_id);
      } else if (data.doc_ids) {
        pollStatus(data.doc_ids[0]); // Poll first if multiple
      } else {
        setStatus('Upload complete!');
        setUploading(false);
      }
    } catch (err) {
      console.error(err);
      setStatus('Upload failed.');
      setUploading(false);
    }
  };

  const pollStatus = (docId) => {
    setStatus('Processing document...');
    const interval = setInterval(async () => {
      try {
        const res = await fetch(`/api/documents/${docId}/status`);
        const data = await res.json();
        if (data.status === 'completed' || data.status === 'ready' || data.status === 'done') {
          clearInterval(interval);
          setStatus('Document ready!');
          setUploading(false);
        } else if (data.status === 'error' || data.status === 'failed') {
          clearInterval(interval);
          setStatus('Processing failed.');
          setUploading(false);
        }
      } catch (e) {
        clearInterval(interval);
        setUploading(false);
      }
    }, 2000);
  };

  return (
    <div>
      <div className="view-header">
        <h2 className="view-title">Upload Documents</h2>
        <p className="view-subtitle">Add files to your knowledge base.</p>
      </div>

      <div className="card glass-panel">
        <div 
          className={`upload-zone ${dragActive ? 'drag-active' : ''}`}
          onDragEnter={handleDrag}
          onDragLeave={handleDrag}
          onDragOver={handleDrag}
          onDrop={handleDrop}
          onClick={() => document.getElementById('file-upload').click()}
        >
          <input 
            type="file" 
            id="file-upload" 
            multiple 
            style={{ display: 'none' }} 
            onChange={(e) => { if(e.target.files) handleFiles(e.target.files); }}
          />
          
          {uploading ? (
            <motion.div animate={{ rotate: 360 }} transition={{ repeat: Infinity, duration: 1, ease: "linear" }}>
              <Loader2 className="upload-icon" />
            </motion.div>
          ) : status === 'Document ready!' || status === 'Upload complete!' ? (
            <CheckCircle className="upload-icon" style={{ color: 'var(--success)' }} />
          ) : (
            <UploadCloud className="upload-icon" />
          )}

          <h3>{status || 'Drag & Drop files here'}</h3>
          <p style={{ color: 'var(--text-secondary)' }}>or click to browse files</p>
        </div>
      </div>
    </div>
  );
}
