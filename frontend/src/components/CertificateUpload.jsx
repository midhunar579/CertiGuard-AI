import { useState, useRef, useCallback, useEffect } from "react";

const API_BASE_URL = (
  import.meta.env.VITE_API_URL || "https://certiguard-ai-1-9k84.onrender.com"
).replace(/\/+$/, "");
const API_URL = `${API_BASE_URL}/upload-certificate`;

const ALLOWED_TYPES = ["application/pdf", "image/jpeg", "image/png"];
const MAX_SIZE_MB = 10;
const IMAGE_TECHNIQUES = [
  "Grayscale Conversion",
  "Noise Removal",
  "Contrast Enhancement",
  "Image Resizing",
  "Edge Detection",
];

/* -----------------------------------------------------------------------
   Helper – friendly label for each detail key
   ----------------------------------------------------------------------- */
const DETAIL_LABELS = {
  student_name:    "Student Name",
  register_number: "Register Number",
  institution:     "Institution",
  course:          "Course / Programme",
  marks:           "Marks Obtained",
  date_of_issue:   "Date of Issue",
};

/* -----------------------------------------------------------------------
   Helper – pick icon based on file extension
   ----------------------------------------------------------------------- */
function fileIcon(filename) {
  const ext = filename.split(".").pop().toLowerCase();
  if (ext === "pdf") return "📄";
  if (["jpg", "jpeg", "png"].includes(ext)) return "🖼️";
  return "📎";
}

/* -----------------------------------------------------------------------
   CopyHashButton
   ----------------------------------------------------------------------- */
function CopyHashButton({ hash }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(hash);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    } catch {
      /* Clipboard API unavailable – fallback */
      const el = document.createElement("textarea");
      el.value = hash;
      document.body.appendChild(el);
      el.select();
      document.execCommand("copy");
      document.body.removeChild(el);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    }
  };

  return (
    <button
      id="copy-hash-btn"
      className={`btn-copy${copied ? " copied" : ""}`}
      onClick={handleCopy}
      title="Copy hash to clipboard"
    >
      {copied ? "✓ Copied!" : "⧉ Copy"}
    </button>
  );
}

/* -----------------------------------------------------------------------
   ResultsPanel – shows everything returned by the backend
   ----------------------------------------------------------------------- */
function ResultsPanel({ data, originalFile, originalPreview }) {
  const { filename, certificate_hash, extracted_details, extracted_text } = data;
  const isImageFile = originalFile?.type.startsWith("image/");
  const forgeryAnalysis = data.forgery_analysis;
  const allNotDetected =
    Object.values(extracted_details).every((v) => v === "Not detected");

  return (
    <section className="glass-card results-card" aria-label="Verification results">
      <h2 className="results-title">
        <span>✅</span> Verification Results
      </h2>

      {/* File name */}
      <div className="result-section">
        <p className="result-section-label">Uploaded File</p>
        <span className="filename-pill">
          <span>{fileIcon(filename)}</span>
          <span>{filename}</span>
        </span>
      </div>

      {/* Double SHA-256 hash */}
      <div className="result-section">
        <p className="result-section-label">Certificate Hash (Double SHA-256)</p>
        <div className="hash-box" role="region" aria-label="Certificate hash">
          <span id="hash-value" className="hash-value">{certificate_hash}</span>
          <CopyHashButton hash={certificate_hash} />
        </div>
      </div>

      <div className="result-section">
        <p className="result-section-label">Image Preprocessing Preview</p>
        {data.processed_image ? (
          <div className={`image-preview-grid${isImageFile ? "" : " image-preview-single"}`}>
            {isImageFile && originalPreview && (
              <figure className="image-preview-item">
                <figcaption>Original Image</figcaption>
                <img src={originalPreview} alt={`Original ${filename}`} />
              </figure>
            )}
            <figure className="image-preview-item">
              <figcaption>
                {isImageFile ? "After Preprocessing" : "Preprocessed Scanned Page"}
              </figcaption>
              <img src={data.processed_image} alt={`Preprocessed ${filename}`} />
            </figure>
          </div>
        ) : (
          <p className="empty-text">
            {isImageFile
              ? "A processed image preview is not available."
              : "This PDF contains embedded text, so image preprocessing was not needed."}
          </p>
        )}
      </div>

      <div className="result-section">
        <p className="result-section-label">Forgery Heatmap</p>
        {forgeryAnalysis ? (
          <>
            <p className="forgery-method">{forgeryAnalysis.method}</p>
            <div className="image-preview-grid">
              <figure className="image-preview-item">
                <figcaption>Original Image</figcaption>
                <img
                  src={forgeryAnalysis.original_image}
                  alt={`Original image analyzed for ${filename}`}
                />
              </figure>
              <figure className="image-preview-item">
                <figcaption>Forgery Heatmap</figcaption>
                <img
                  src={forgeryAnalysis.heatmap}
                  alt={`JPEG recompression error heatmap for ${filename}`}
                />
              </figure>
            </div>
            <p className="forgery-notice">{forgeryAnalysis.notice}</p>
          </>
        ) : (
          <p className="empty-text">A forgery heatmap is not available.</p>
        )}
      </div>

      {/* Extracted certificate details */}
      <div className="result-section">
        <p className="result-section-label">Extracted Certificate Details</p>
        {allNotDetected ? (
          <p className="empty-text">
            No structured fields were detected. Review the extracted text below.
          </p>
        ) : (
          <div className="details-grid">
            {Object.entries(extracted_details).map(([key, value]) => (
              <div key={key} className="detail-item">
                <p className="detail-item-label">{DETAIL_LABELS[key] ?? key}</p>
                <p
                  className={`detail-item-value${value === "Not detected" ? " not-detected" : ""}`}
                >
                  {value}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Full extracted text */}
      <div className="result-section">
        <p className="result-section-label">Full Extracted Text</p>
        {extracted_text ? (
          <pre
            id="extracted-text"
            className="extracted-text-box"
            role="region"
            aria-label="Full extracted text"
          >
            {extracted_text}
          </pre>
        ) : (
          <p className="empty-text">
            No text could be extracted from this certificate.
          </p>
        )}
      </div>
    </section>
  );
}

/* -----------------------------------------------------------------------
   Main component
   ----------------------------------------------------------------------- */
export default function CertificateUpload() {
  const [file, setFile]       = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const [status, setStatus]   = useState(null); // { type, message }
  const [loading, setLoading] = useState(false);
  const [result, setResult]   = useState(null);
  const [techniqueStates, setTechniqueStates] = useState({});
  const [forgeryStatus, setForgeryStatus] = useState("Waiting for file");
  const [originalPreview, setOriginalPreview] = useState(null);
  const inputRef              = useRef(null);
  const previewUrlRef         = useRef(null);
  const imageProcessingStatus = result
    ? "Complete"
    : loading
      ? "Processing"
      : file
        ? "Ready to run"
        : "Waiting for file";

  useEffect(() => () => {
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
  }, []);

  const updateOriginalPreview = (selectedFile) => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
    }

    const previewUrl = selectedFile?.type.startsWith("image/")
      ? URL.createObjectURL(selectedFile)
      : null;
    previewUrlRef.current = previewUrl;
    setOriginalPreview(previewUrl);
  };

  /* ---- file validation ---- */
  const validate = useCallback((selectedFile) => {
    if (!selectedFile) return "No file selected.";
    if (!ALLOWED_TYPES.includes(selectedFile.type)) {
      return "Invalid file type. Please upload a PDF, JPG, JPEG, or PNG.";
    }
    if (selectedFile.size === 0) {
      return "The selected file is empty.";
    }
    if (selectedFile.size > MAX_SIZE_MB * 1024 * 1024) {
      return `File is too large. Maximum allowed size is ${MAX_SIZE_MB} MB.`;
    }
    return null;
  }, []);

  const handleFileSelect = (selectedFile) => {
    const error = validate(selectedFile);
    if (error) {
      setStatus({ type: "error", message: error });
      setFile(null);
      setResult(null);
      setTechniqueStates({});
      setForgeryStatus("Waiting for file");
      updateOriginalPreview(null);
      return;
    }
    setFile(selectedFile);
    setStatus(null);
    setResult(null);
    setTechniqueStates(Object.fromEntries(IMAGE_TECHNIQUES.map((name) => [name, "Ready"])));
    setForgeryStatus("Ready to run");
    updateOriginalPreview(selectedFile);
  };

  /* ---- drag-and-drop ---- */
  const onDragOver  = (e) => { e.preventDefault(); setDragOver(true); };
  const onDragLeave = ()  => setDragOver(false);
  const onDrop      = (e) => {
    e.preventDefault();
    setDragOver(false);
    handleFileSelect(e.dataTransfer.files[0]);
  };

  /* ---- upload ---- */
  const handleUpload = async () => {
    if (!file) {
      setStatus({ type: "warn", message: "Please select a certificate file first." });
      return;
    }

    const formData = new FormData();
    formData.append("certificate", file);

    setLoading(true);
    setStatus(null);
    setResult(null);
    setTechniqueStates(Object.fromEntries(IMAGE_TECHNIQUES.map((name) => [name, "Ready"])));
    setForgeryStatus("Ready to run");

    try {
      const response = await fetch(API_URL, {
        method: "POST",
        headers: { Accept: "text/event-stream" },
        body: formData,
      });

      if (!response.ok) {
  const responseText = await response.text();

  let errorMessage = responseText || `Server error (HTTP ${response.status})`;

  try {
    const errorData = JSON.parse(responseText);
    errorMessage =
      errorData.detail || errorData.message || errorMessage;
  } catch {
    // Keep the original response text
  }

  throw new Error(errorMessage);
}

      if (!response.body) {
        throw new Error("The server did not provide a processing progress stream.");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let processedResult = null;
      const handleEvent = (frame) => {
        const eventName = frame.match(/^event:\s*(.+)$/m)?.[1];
        const dataLine = frame.match(/^data:\s*(.+)$/m)?.[1];
        if (!eventName || !dataLine) return;

        const payload = JSON.parse(dataLine);
        if (eventName === "progress") {
          if (payload.type === "forgery") {
            setForgeryStatus(payload.status === "processing" ? "Processing" : "Complete");
          } else if (payload.status === "skipped") {
            setTechniqueStates(
              Object.fromEntries(IMAGE_TECHNIQUES.map((name) => [name, "Skipped"]))
            );
          } else {
            setTechniqueStates((current) => ({
              ...current,
              [payload.technique]:
                payload.status === "processing" ? "Processing" : "Complete",
            }));
          }
        } else if (eventName === "result") {
          processedResult = payload;
        } else if (eventName === "error") {
          throw new Error(payload.detail ?? "Certificate processing failed.");
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() ?? "";
        frames.forEach(handleEvent);
        if (done) break;
      }
      if (buffer.trim()) handleEvent(buffer);
      if (!processedResult) {
        throw new Error("The server finished without returning certificate results.");
      }
      setResult(processedResult);
      setStatus({ type: "success", message: processedResult.message });
    } catch (err) {
      setForgeryStatus((current) => current === "Processing" ? "Failed" : current);
      if (err instanceof TypeError && err.message.toLowerCase().includes("fetch")) {
        setStatus({
          type: "error",
          message:
            "Cannot reach the backend server. Make sure it is running at http://127.0.0.1:8000.",
        });
      } else {
        setStatus({ type: "error", message: err.message ?? "An unexpected error occurred." });
      }
    } finally {
      setLoading(false);
    }
  };

  /* ---- alert icon helper ---- */
  const alertIcon = { success: "✅", error: "❌", warn: "⚠️" };

  return (
    <>
      <header className="site-header">
        <div className="topbar">
          <a className="brandmark" href="#" aria-label="CertiGuard AI home">
            <span className="brandmark-icon" aria-hidden="true">
              <svg viewBox="0 0 32 32" fill="none">
                <path d="M16 3 27 7v8c0 7.2-4.7 11.7-11 14C9.7 26.7 5 22.2 5 15V7l11-4Z" />
                <path d="m11 16 3.2 3.2L21.5 12" />
              </svg>
            </span>
            <span>CertiGuard <strong>AI</strong></span>
          </a>
          <div className="privacy-indicator">
            <span className="privacy-dot" />
            Private, local-first analysis
          </div>
        </div>
        <div className="hero-content">
          <p className="hero-eyebrow"><span /> DOCUMENT TRUST, REIMAGINED</p>
          <h1 className="site-title">
            Verify every certificate.<br />
            <span>Protect every achievement.</span>
          </h1>
          <p className="site-subtitle">
            Extract key details, review a forgery heatmap, and create a unique
            integrity fingerprint — all in one secure workspace.
          </p>
          <div className="hero-capabilities" aria-label="Verification capabilities">
            <span><b>01</b> OCR extraction</span>
            <span><b>02</b> Image preprocessing</span>
            <span><b>03</b> Forgery heatmap</span>
          </div>
        </div>
      </header>

      <main className="page-wrapper" id="main-content">
        <div className="workflow-rail" aria-label="Verification workflow">
          <div className={`workflow-node${file ? " workflow-node-ready" : " workflow-node-current"}`}>
            <span className="workflow-node-index">01</span>
            <span><strong>Upload</strong><small>Choose a certificate</small></span>
          </div>
          <span className="workflow-connector" />
          <div className={`workflow-node${loading || result ? " workflow-node-current" : ""}`}>
            <span className="workflow-node-index">02</span>
            <span><strong>Analyze</strong><small>Prepare &amp; inspect</small></span>
          </div>
          <span className="workflow-connector" />
          <div className={`workflow-node${result ? " workflow-node-ready" : ""}`}>
            <span className="workflow-node-index">03</span>
            <span><strong>Review</strong><small>Explore your results</small></span>
          </div>
        </div>

        {/* Upload card */}
        <section className="glass-card upload-card" aria-label="Certificate upload">
          <div className="upload-card-heading">
            <div>
              <p className="section-eyebrow">START A NEW CHECK</p>
              <h2 className="upload-card-title">Upload a certificate</h2>
            </div>
            <span className="secure-tag">
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <path d="M8 1.5 13 3.3v3.6c0 3.3-2.1 5.4-5 6.6-2.9-1.2-5-3.3-5-6.6V3.3L8 1.5Z" />
                <path d="m5.8 7.4 1.5 1.5 3-3.1" />
              </svg>
              SECURE UPLOAD
            </span>
          </div>

          {/* Drop zone */}
          <div
            id="drop-zone"
            className={`drop-zone${dragOver ? " drag-over" : ""}`}
            onDragOver={onDragOver}
            onDragLeave={onDragLeave}
            onDrop={onDrop}
            role="button"
            aria-label="Drop zone for certificate upload"
            tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && inputRef.current?.click()}
          >
            <input
              ref={inputRef}
              id="certificate-file-input"
              type="file"
              accept=".pdf,.jpg,.jpeg,.png"
              aria-label="Select certificate file"
              onChange={(e) => handleFileSelect(e.target.files[0])}
            />
            <span className="drop-zone-icon" aria-hidden="true">
              <svg viewBox="0 0 48 48" fill="none">
                <path d="M24 31V10m0 0-8 8m8-8 8 8" />
                <path d="M11 28v8a3 3 0 0 0 3 3h20a3 3 0 0 0 3-3v-8" />
              </svg>
            </span>
            <p className="drop-zone-label">
              <strong>Drop your certificate here</strong>
            </p>
            <p className="drop-zone-hint">or <span>browse files</span> from your device</p>
            <div className="accepted-formats">
              <span>PDF</span><span>JPG</span><span>PNG</span>
              <i /> Maximum file size 10 MB
            </div>
          </div>

          {/* Selected file chip */}
          {file && (
            <div className="selected-file-chip" role="status" aria-live="polite">
              <span className="file-icon" aria-hidden="true">{fileIcon(file.name)}</span>
              <span className="file-name">{file.name}</span>
              <span style={{ color: "var(--text-muted)", fontSize: "12px" }}>
                ({(file.size / 1024).toFixed(1)} KB)
              </span>
            </div>
          )}

          <section
            className={`processing-step${loading ? " processing-step-active" : ""}${result ? " processing-step-complete" : ""}`}
            aria-label="Image processing"
            aria-live="polite"
          >
            <div className="processing-step-heading">
              <div>
                <h3>Image Processing</h3>
              </div>
              <span className="processing-step-status">{imageProcessingStatus}</span>
            </div>
            <p className="processing-step-description">
              Images and scanned PDF pages are prepared automatically before OCR.
              Digital PDFs with embedded text can skip this step.
            </p>
            <ul className="processing-techniques">
              {IMAGE_TECHNIQUES.map((technique) => (
                <li key={technique}>
                  <span>{technique}</span>
                  <span className={`technique-status technique-status-${(techniqueStates[technique] ?? "Waiting").toLowerCase()}`}>
                    {techniqueStates[technique] ?? "Waiting"}
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <section
            className={`processing-step${forgeryStatus === "Processing" ? " processing-step-active" : ""}${forgeryStatus === "Complete" ? " processing-step-complete" : ""}`}
            aria-label="Forgery detection and heatmap generation"
            aria-live="polite"
          >
            <div className="processing-step-heading">
              <div>
                <h3>Forgery Detection &amp; Heatmap</h3>
              </div>
              <span className={`processing-step-status${forgeryStatus === "Failed" ? " processing-step-status-failed" : ""}`}>
                {forgeryStatus}
              </span>
            </div>
            <p className="processing-step-description">
              An explainable JPEG recompression-error baseline highlights areas
              with different compression artifacts. It is not a trained AI model.
            </p>
          </section>

          {/* Upload button */}
          <button
            id="upload-btn"
            className="btn-primary"
            onClick={handleUpload}
            disabled={loading || !file}
            aria-busy={loading}
          >
            {loading ? (
              <>
                <span className="spinner" aria-hidden="true"></span>
                Processing…
              </>
            ) : (
              "Verify Certificate"
            )}
          </button>

          {/* Status alert */}
          {status && (
            <div
              id="status-alert"
              className={`alert alert-${status.type}`}
              role="alert"
              aria-live="assertive"
            >
              <span className="alert-icon" aria-hidden="true">
                {alertIcon[status.type]}
              </span>
              <span>{status.message}</span>
            </div>
          )}
        </section>

        {/* Results */}
        {result && (
          <ResultsPanel
            data={result}
            originalFile={file}
            originalPreview={originalPreview}
          />
        )}

      </main>

      <footer className="site-footer" role="contentinfo">
        <span className="footer-brand">CertiGuard <strong>AI</strong></span>
        <p>Certificate data is processed locally and never sent to external services.</p>
        <span className="footer-status"><i /> SYSTEM OPERATIONAL</span>
      </footer>
    </>
  );
}