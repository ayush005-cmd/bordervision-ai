import { useRef, useState } from "react";
import { UploadCloud } from "lucide-react";
import { Card } from "./ui";
import { api } from "../services/api";
import { formatBytes, validateFile } from "../utils/format";

export default function UploadPanel({ limits, onUploaded }) {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState(null); // null = idle
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const uploading = progress !== null;

  async function handleFile(file) {
    setError(null);
    setNotice(null);
    const problem = validateFile(file, limits);
    if (problem) {
      setError(problem);
      return;
    }
    setProgress(0);
    try {
      const video = await api.uploadVideo(file, setProgress);
      setNotice(`Uploaded "${video.original_name}".`);
      onUploaded?.(video);
    } catch (e) {
      setError(e.message);
    } finally {
      setProgress(null);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  const accept = limits ? limits.allowed_extensions.join(",") : "video/*";

  return (
    <Card className="p-5">
      <h3 className="text-sm text-fg">Upload video</h3>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!uploading) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (!uploading && e.dataTransfer.files[0]) handleFile(e.dataTransfer.files[0]);
        }}
        className={`mt-3 flex flex-col items-center rounded-lg border-2 border-dashed px-4 py-6 text-center transition ${
          dragging ? "border-primary bg-primary/10" : "border-line-strong"
        }`}
      >
        <UploadCloud className="h-8 w-8 text-muted" />
        <p className="mt-2 text-sm text-fg2">Drag a video here, or</p>
        <button
          type="button"
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
          className="mt-2 btn btn-primary"
        >
          Choose file
        </button>
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          data-testid="file-input"
          className="hidden"
          onChange={(e) => e.target.files[0] && handleFile(e.target.files[0])}
        />
        {limits && (
          <p className="mt-3 text-xs text-muted">
            {limits.allowed_extensions.join(", ")} · up to {formatBytes(limits.max_upload_size_bytes)}
          </p>
        )}
      </div>

      {uploading && (
        <div className="mt-4" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-2 overflow-hidden rounded bg-line">
            <div className="h-full bg-primary transition-all" style={{ width: `${progress}%` }} />
          </div>
          <p className="mt-1 text-xs text-muted">
            {progress < 100 ? `Uploading… ${progress}%` : "Validating video…"}
          </p>
        </div>
      )}
      {error && (
        <p role="alert" className="mt-4 rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="mt-4 rounded-md bg-success/10 px-3 py-2 text-sm text-success">
          {notice}
        </p>
      )}
    </Card>
  );
}
