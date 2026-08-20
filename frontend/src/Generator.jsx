import React, { useState, useRef, useEffect } from 'react';
import { FileText, Loader2, Sparkles } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const MULTIPASS_STYLES = new Set(['manual', 'release_notes']);

const STAGE_MESSAGES = {
  multipass: [
    'Retrieving relevant source material…',
    'Planning a persona-scoped outline…',
    'Drafting the next section…',
    'Cross-checking citations…',
    'Formatting the document…',
  ],
  sourceFaithful: [
    'Reading the base document…',
    'Selecting sections for this persona…',
    'Adapting the next section…',
    'Placing images inline…',
    'Formatting the document…',
  ],
  liveCrawl: [
    'Logging into the live application…',
    'Selecting sections for this persona…',
    'Navigating to the next screen…',
    'Capturing a fresh screenshot…',
    'Writing the adapted explanation…',
    'Formatting the document…',
  ],
  simple: [
    'Retrieving relevant source material…',
    'Synthesizing content…',
    'Formatting the document…',
  ],
};

// Dates must be in the future or the search returns nothing. The form takes
// day / month / year as three separate fields, so they're split here too.
const futureDate = (daysAhead) => {
  const d = new Date();
  d.setDate(d.getDate() + daysAhead);
  return {
    day: String(d.getDate()).padStart(2, '0'),
    month: d.toLocaleString('en-US', { month: 'short' }).toUpperCase(),
    year: String(d.getFullYear()),
  };
};

const DEFAULT_DEPART = futureDate(30);
const DEFAULT_RETURN = futureDate(37);

export default function Generator() {
  const [topic, setTopic] = useState('');
  const [style, setStyle] = useState('manual');
  const [persona, setPersona] = useState('');
  const [report, setReport] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [loadingStage, setLoadingStage] = useState('');
  const [documents, setDocuments] = useState([]);
  const [baseDocId, setBaseDocId] = useState('');
  const [crawlEnabled, setCrawlEnabled] = useState(false);
  const [crawlUrl, setCrawlUrl] = useState('https://app-aai-uat-wapp-neu-01.azurewebsites.net/en');
  const [crawlName, setCrawlName] = useState('QA Tester');
  const [crawlEmail, setCrawlEmail] = useState('qa.tester@example.com');
  const [crawlOffice, setCrawlOffice] = useState('TEST01');
  const [testData, setTestData] = useState({
    origin: 'HEL',
    destination: 'LHR',
    depart_day: DEFAULT_DEPART.day,
    depart_month: DEFAULT_DEPART.month,
    depart_year: DEFAULT_DEPART.year,
    return_day: DEFAULT_RETURN.day,
    return_month: DEFAULT_RETURN.month,
    return_year: DEFAULT_RETURN.year,
    passengers: '1',
    trip_type: 'Round Trip',
  });
  const [runId, setRunId] = useState('');
  const [steps, setSteps] = useState([]);
  const [runLog, setRunLog] = useState('');
  const stageTimerRef = useRef(null);
  const eventSourceRef = useRef(null);
  const stepsEndRef = useRef(null);

  const setTd = (key, value) => setTestData((prev) => ({ ...prev, [key]: value }));

  useEffect(() => {
    fetch('/api/documents')
      .then((res) => res.json())
      .then((data) => {
        const docxDocs = (data.documents || []).filter(
          (d) => d.status === 'processed' && d.filename && d.filename.toLowerCase().endsWith('.docx')
        );
        setDocuments(docxDocs);
      })
      .catch((err) => console.error('Failed to load documents', err));
  }, []);

  const startLoadingAnimation = (currentStyle, hasBaseDoc, isLiveCrawl) => {
    const stages = isLiveCrawl
      ? STAGE_MESSAGES.liveCrawl
      : hasBaseDoc
      ? STAGE_MESSAGES.sourceFaithful
      : MULTIPASS_STYLES.has(currentStyle) ? STAGE_MESSAGES.multipass : STAGE_MESSAGES.simple;
    let i = 0;
    setLoadingStage(stages[0]);
    stageTimerRef.current = setInterval(() => {
      i = (i + 1) % stages.length;
      setLoadingStage(stages[i]);
    }, 2600);
  };

  const stopLoadingAnimation = () => {
    if (stageTimerRef.current) {
      clearInterval(stageTimerRef.current);
      stageTimerRef.current = null;
    }
    setLoadingStage('');
  };

  useEffect(() => () => {
    stopLoadingAnimation();
    if (eventSourceRef.current) eventSourceRef.current.close();
  }, []);

  useEffect(() => {
    stepsEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [steps]);

  const isLiveCrawlActive = crawlEnabled && !!baseDocId;

  const buildCrawlConfig = () => ({
    app_url: crawlUrl,
    login_name: crawlName,
    login_email: crawlEmail,
    login_office: crawlOffice,
    test_data: testData,
  });

  const buildRequestBody = () => ({
    topic,
    doc_ids: baseDocId ? [baseDocId] : [],
    style: style,
    format: 'markdown',
    persona: persona,
    crawl: isLiveCrawlActive ? buildCrawlConfig() : null,
  });

  /**
   * Live-crawl runs take minutes, so they go through the job + SSE endpoints
   * rather than one blocking request: the walkthrough streams step-by-step
   * into the UI as it happens instead of hiding behind a spinner.
   */
  const startLiveRun = async () => {
    setSteps([]);
    setRunLog('Starting…');
    setReport('');
    setRunId('');

    const res = await fetch('/api/manual/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        topic,
        doc_ids: [baseDocId],
        style,
        persona,
        crawl: buildCrawlConfig(),
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Could not start the walkthrough');
    }
    const { run_id } = await res.json();
    setRunId(run_id);

    await new Promise((resolve, reject) => {
      const es = new EventSource(`/api/manual/${run_id}/stream`);
      eventSourceRef.current = es;

      es.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (data.type === 'log') {
          setRunLog(data.message || '');
        } else if (data.type === 'step_start') {
          setRunLog(`Step ${data.index + 1} of ${data.total}: ${data.title}`);
        } else if (data.type === 'step_done') {
          setSteps((prev) => [...prev, data]);
        } else if (data.type === 'done') {
          es.close();
          eventSourceRef.current = null;
          resolve();
        } else if (data.type === 'error') {
          es.close();
          eventSourceRef.current = null;
          reject(new Error(data.message || 'Walkthrough failed'));
        }
      };
      es.onerror = () => {
        es.close();
        eventSourceRef.current = null;
        reject(new Error('Lost connection to the walkthrough stream'));
      };
    });

    const resultRes = await fetch(`/api/manual/${run_id}/result`);
    if (!resultRes.ok) throw new Error('Walkthrough finished but the result could not be read');
    const result = await resultRes.json();
    setReport(result.content);
    setRunLog('');
    return run_id;
  };

  const handleGenerate = async () => {
    if (!topic.trim()) {
      setError('Please describe what the document should cover.');
      return;
    }
    setError('');
    setLoading(true);
    startLoadingAnimation(style, !!baseDocId, isLiveCrawlActive);
    try {
      if (isLiveCrawlActive) {
        await startLiveRun();
      } else {
        const res = await fetch('/api/generate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(buildRequestBody())
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Generation failed');
        }
        const data = await res.json();
        setReport(data.content);
      }
    } catch (err) {
      console.error(err);
      setError(err.message || 'Generation failed');
    }
    stopLoadingAnimation();
    setLoading(false);
  };

  const handleDownloadDocx = async () => {
    if (!topic.trim()) {
      setError('Please describe what the document should cover.');
      return;
    }
    setError('');
    setLoading(true);
    startLoadingAnimation(style, !!baseDocId, isLiveCrawlActive);
    try {
      // A finished live run is already fully generated — download it directly
      // instead of paying for a second multi-minute walkthrough.
      let res;
      if (runId && report) {
        res = await fetch(`/api/manual/${runId}/docx`);
      } else if (isLiveCrawlActive) {
        const freshRunId = await startLiveRun();
        res = await fetch(`/api/manual/${freshRunId}/docx`);
      } else if (report) {
        res = await fetch('/api/convert/docx', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ content: report, topic, style })
        });
      } else {
        res = await fetch('/api/generate/docx', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(buildRequestBody())
        });
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Generation failed');
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Generated_${style}_document.docx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      console.error(err);
      setError(err.message || 'Generation failed');
    }
    stopLoadingAnimation();
    setLoading(false);
  };

  return (
    <div>
      <div className="view-header">
        <h2 className="view-title">Document Generator</h2>
        <p className="view-subtitle">Generate comprehensive role-based documents from your knowledge base.</p>
      </div>

      <div className="card glass-panel" style={{ marginBottom: '24px' }}>
        <textarea
          className="input-field"
          style={{ width: '100%', minHeight: '80px', marginBottom: '12px', resize: 'vertical' }}
          placeholder="What should this document cover? E.g. 'Ticket escalation workflow' or 'Quarterly billing reconciliation process'"
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
        />
        <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
          <select
            className="input-field"
            style={{ flex: 1, minWidth: '150px' }}
            value={persona}
            onChange={(e) => setPersona(e.target.value)}
          >
            <option value="">Generic (No Persona)</option>
            <option value="Service Desk Agent">Service Desk Agent</option>
            <option value="Business User">Business User</option>
          </select>
          <select
            className="input-field"
            style={{ minWidth: '150px' }}
            value={style}
            onChange={(e) => setStyle(e.target.value)}
          >
            <option value="summary">Summary</option>
            <option value="report">Report</option>
            <option value="analysis">Analysis</option>
            <option value="explanation">Explanation</option>
            <option value="tutorial">Tutorial</option>
            <option value="manual">Role-based Manual</option>
            <option value="release_notes">Release Notes</option>
          </select>
          <button className="btn btn-primary" onClick={handleGenerate} disabled={loading}>
            {loading ? <Loader2 className="upload-icon" style={{ width: 20, height: 20, animation: 'spin 1s linear infinite' }} /> : <FileText size={20} />}
            Generate
          </button>
          <button className="btn btn-secondary" onClick={handleDownloadDocx} disabled={loading}>
            {loading ? <Loader2 className="upload-icon" style={{ width: 20, height: 20, animation: 'spin 1s linear infinite' }} /> : <FileText size={20} />}
            Download DOCX
          </button>
        </div>

        {MULTIPASS_STYLES.has(style) && (
          <div style={{ marginTop: '12px' }}>
            <select
              className="input-field"
              value={baseDocId}
              onChange={(e) => setBaseDocId(e.target.value)}
            >
              <option value="">Synthesize from knowledge base (no base document)</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>{d.filename}</option>
              ))}
            </select>
            <p style={{ color: 'var(--text-secondary)', fontSize: '13px', marginTop: '6px' }}>
              {baseDocId
                ? "Source-faithful mode: walks this document's real sections, tables, and images, and adapts them for the persona instead of synthesizing new content."
                : 'Optionally pick a base document to adapt directly, keeping its real structure and images, instead of synthesizing from the whole knowledge base.'}
            </p>

            {baseDocId && (
              <div style={{ marginTop: '12px' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '14px' }}>
                  <input
                    type="checkbox"
                    checked={crawlEnabled}
                    onChange={(e) => setCrawlEnabled(e.target.checked)}
                  />
                  Capture fresh screenshots from the live application
                </label>

                {crawlEnabled && (
                  <div style={{ marginTop: '10px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <input
                      className="input-field"
                      placeholder="Application URL"
                      value={crawlUrl}
                      onChange={(e) => setCrawlUrl(e.target.value)}
                    />
                    <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                      <input
                        className="input-field"
                        style={{ flex: 1, minWidth: '120px' }}
                        placeholder="Name"
                        value={crawlName}
                        onChange={(e) => setCrawlName(e.target.value)}
                      />
                      <input
                        className="input-field"
                        style={{ flex: 1, minWidth: '160px' }}
                        placeholder="Email"
                        value={crawlEmail}
                        onChange={(e) => setCrawlEmail(e.target.value)}
                      />
                      <input
                        className="input-field"
                        style={{ flex: 1, minWidth: '100px' }}
                        placeholder="Office ID"
                        value={crawlOffice}
                        onChange={(e) => setCrawlOffice(e.target.value)}
                      />
                    </div>
                    <div className="testdata-block">
                      <p className="testdata-title">Search values used to walk the booking flow</p>
                      <p className="testdata-hint">
                        These must return real results in the target environment. The later screens
                        (Passenger details, Seats and Services, Order Confirmation) stay disabled until a
                        search succeeds, so they can only be captured if these values find flights.
                      </p>
                      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                        <input
                          className="input-field" style={{ flex: 1, minWidth: '90px' }}
                          placeholder="From (e.g. HEL)" value={testData.origin}
                          onChange={(e) => setTd('origin', e.target.value.toUpperCase())}
                        />
                        <input
                          className="input-field" style={{ flex: 1, minWidth: '90px' }}
                          placeholder="To (e.g. LHR)" value={testData.destination}
                          onChange={(e) => setTd('destination', e.target.value.toUpperCase())}
                        />
                        <select
                          className="input-field" style={{ flex: 1, minWidth: '120px' }}
                          value={testData.trip_type}
                          onChange={(e) => setTd('trip_type', e.target.value)}
                        >
                          <option value="Round Trip">Round Trip</option>
                          <option value="Oneway">Oneway</option>
                        </select>
                        <input
                          className="input-field" style={{ width: '90px' }}
                          placeholder="Pax" value={testData.passengers}
                          onChange={(e) => setTd('passengers', e.target.value)}
                        />
                      </div>
                      <div className="testdata-dates">
                        <span className="testdata-label">Depart</span>
                        <input className="input-field date-part" placeholder="DD" value={testData.depart_day}
                          onChange={(e) => setTd('depart_day', e.target.value)} />
                        <input className="input-field date-part" placeholder="MMM" value={testData.depart_month}
                          onChange={(e) => setTd('depart_month', e.target.value.toUpperCase())} />
                        <input className="input-field date-part" placeholder="YYYY" value={testData.depart_year}
                          onChange={(e) => setTd('depart_year', e.target.value)} />
                        {testData.trip_type === 'Round Trip' && (
                          <>
                            <span className="testdata-label">Return</span>
                            <input className="input-field date-part" placeholder="DD" value={testData.return_day}
                              onChange={(e) => setTd('return_day', e.target.value)} />
                            <input className="input-field date-part" placeholder="MMM" value={testData.return_month}
                              onChange={(e) => setTd('return_month', e.target.value.toUpperCase())} />
                            <input className="input-field date-part" placeholder="YYYY" value={testData.return_year}
                              onChange={(e) => setTd('return_year', e.target.value)} />
                          </>
                        )}
                      </div>
                    </div>

                    <p style={{ color: 'var(--text-secondary)', fontSize: '13px' }}>
                      Opens a real browser and walks the workflow from the base document in one continuous
                      pass, capturing a fresh screenshot per step. Progress streams below as it happens.
                      Any step that can't be reached falls back to the reference document's original
                      screenshot. Expect several minutes for a full manual.
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {error && <p style={{ color: 'var(--danger, #e53e3e)', marginTop: '12px' }}>{error}</p>}
      </div>

      {loading && (
        <div className="card glass-panel generating-panel">
          <div className="generating-doc">
            <svg viewBox="0 0 72 88" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect className="doc-page" x="4" y="4" width="64" height="80" rx="8" fill="rgba(139, 92, 246, 0.12)" stroke="var(--accent-primary)" strokeWidth="2" />
              <rect className="doc-line" x="14" y="20" width="44" height="4" rx="2" fill="var(--accent-secondary)" />
              <rect className="doc-line" x="14" y="32" width="36" height="4" rx="2" fill="var(--accent-secondary)" />
              <rect className="doc-line" x="14" y="44" width="44" height="4" rx="2" fill="var(--accent-secondary)" />
              <rect className="doc-line" x="14" y="56" width="28" height="4" rx="2" fill="var(--accent-secondary)" />
              <rect className="doc-line" x="14" y="68" width="38" height="4" rx="2" fill="var(--accent-secondary)" />
            </svg>
            <Sparkles className="doc-sparkle" size={22} />
          </div>
          <div className="generating-text">
            <p className="generating-stage" key={loadingStage}>{runLog || loadingStage}</p>
            {isLiveCrawlActive ? (
              <p className="generating-hint">
                A real browser window is walking the live application — check your taskbar. Do not close that window.
              </p>
            ) : MULTIPASS_STYLES.has(style) && (
              <p className="generating-hint">
                Role-based manuals and release notes plan an outline, then write each section individually — this can take up to a minute or two.
              </p>
            )}
            <div className="generating-bar"><div className="generating-bar-fill" /></div>
          </div>
        </div>
      )}

      {steps.length > 0 && (
        <div className="card glass-panel walkthrough-panel">
          <div className="walkthrough-header">
            <h3>Live walkthrough</h3>
            <span className="walkthrough-count">
              {steps.filter((s) => s.reached).length} of {steps.length} captured
            </span>
          </div>
          <div className="walkthrough-steps">
            {steps.map((s) => (
              <div key={s.index} className={`walkthrough-step ${s.reached ? 'reached' : 'missed'}`}>
                <div className="walkthrough-step-head">
                  <span className="walkthrough-badge">{s.reached ? '✓' : '!'}</span>
                  <span className="walkthrough-title">{s.index + 1}. {s.title}</span>
                  <span className="walkthrough-outcome">
                    {s.reached ? `captured in ${s.action_count} action${s.action_count === 1 ? '' : 's'}` : s.outcome}
                  </span>
                </div>
                {s.screenshot_b64 && (
                  <img
                    className="walkthrough-shot"
                    src={`data:image/png;base64,${s.screenshot_b64}`}
                    alt={`Screenshot of ${s.title}`}
                  />
                )}
              </div>
            ))}
            <div ref={stepsEndRef} />
          </div>
        </div>
      )}

      {!loading && report && (
        <div className="card glass-panel generated-doc" style={{ padding: '32px', position: 'relative' }}>
          <button 
            className="btn btn-secondary" 
            style={{ position: 'absolute', top: '24px', right: '24px' }}
            onClick={handleDownloadDocx}
          >
            <FileText size={16} style={{ marginRight: '8px' }} /> Download as DOCX
          </button>
          {/* The docx renderer uses <!-- pagebreak --> as an explicit page-break marker
              (see server/main.py); page breaks are a print/document concept with no
              on-screen equivalent, so strip it before rendering here. */}
          <ReactMarkdown remarkPlugins={[remarkGfm]}>
            {report.replace(/<!--\s*pagebreak\s*-->/g, '')}
          </ReactMarkdown>
        </div>
      )}
    </div>
  );
}
