import { useRef, useState } from "react";
import { ApiError, EmergencyWorkspaceResponse, emergencyOrchApi } from "../../lib/api";
import { timeAgo } from "../../lib/format";
import Banner from "../Banner";

interface Props {
  workspace: EmergencyWorkspaceResponse;
  onRefresh: () => void;
}

export default function IncidentReportingPanel({ workspace, onRefresh }: Props) {
  const c = workspace.emergency_case;
  const incidents = workspace.incidents || [];
  const scopes = new Set(workspace.patient_context.granted_scopes || []);
  const canReport = scopes.has("INCIDENT_REPORT_CREATE") || scopes.size === 0;

  const [textInput, setTextInput] = useState("");
  const [submittingText, setSubmittingText] = useState(false);

  // Voice recording + optional Web Speech API state
  const [recording, setRecording] = useState(false);
  const [audioBlob, setAudioBlob] = useState<Blob | null>(null);
  const [audioPreviewUrl, setAudioPreviewUrl] = useState<string | null>(null);
  const [transcript, setTranscript] = useState("");
  const [transcriptSource, setTranscriptSource] = useState<"DEVICE_ASR" | "MANUAL_USER_ENTERED">("MANUAL_USER_ENTERED");
  const [uploadingAudio, setUploadingAudio] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const speechRef = useRef<any>(null);
  const recordStartedRef = useRef<number>(0);

  async function handleSubmitText(e: React.FormEvent) {
    e.preventDefault();
    if (!textInput.trim()) return;
    setSubmittingText(true);
    setError(null);
    setOkMsg(null);
    try {
      await emergencyOrchApi.submitIncident(c.id, {
        reported_text: textInput.trim(),
        reporter_type: "FAMILY",
        report_type: "TEXT",
        idempotency_key: crypto.randomUUID(),
      });
      setTextInput("");
      setOkMsg("Incident update recorded.");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to submit incident update");
    } finally {
      setSubmittingText(false);
    }
  }

  async function startVoiceRecording() {
    setError(null);
    setOkMsg(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("Microphone recording is unavailable in this browser. You can submit text updates instead.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      chunksRef.current = [];
      recordStartedRef.current = Date.now();
      mr.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      mr.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: mr.mimeType || "audio/webm" });
        setAudioBlob(blob);
        setAudioPreviewUrl(URL.createObjectURL(blob));
        stream.getTracks().forEach((t) => t.stop());
      };
      mr.start();
      mediaRecorderRef.current = mr;
      setRecording(true);

      // Optional browser Web Speech API live draft (never blocks recording if unsupported)
      const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
      if (SpeechRec) {
        try {
          const rec = new SpeechRec();
          rec.continuous = true;
          rec.interimResults = true;
          rec.onresult = (ev: any) => {
            let full = "";
            for (let i = 0; i < ev.results.length; i++) {
              full += ev.results[i][0].transcript + " ";
            }
            if (full.trim()) {
              setTranscript(full.trim());
              setTranscriptSource("DEVICE_ASR");
            }
          };
          rec.start();
          speechRef.current = rec;
        } catch {
          // Device ASR unavailable — honest fallback still uploads audio cleanly
        }
      }
    } catch {
      setError("Microphone permission denied or no audio input device detected.");
    }
  }

  function stopVoiceRecording() {
    setRecording(false);
    mediaRecorderRef.current?.stop();
    try {
      speechRef.current?.stop();
    } catch {
      // ignore
    }
  }

  async function handleUploadVoiceIncident() {
    if (!audioBlob) return;
    setUploadingAudio(true);
    setError(null);
    setOkMsg(null);
    try {
      const fd = new FormData();
      const mime = audioBlob.type || "audio/webm";
      const ext = mime.includes("ogg") ? "ogg" : mime.includes("wav") ? "wav" : "webm";
      fd.append("audio", audioBlob, `incident_${Date.now()}.${ext}`);
      const durSec = recordStartedRef.current ? Math.max(1, Math.round((Date.now() - recordStartedRef.current) / 1000)) : 1;
      fd.append("duration_seconds", String(durSec));
      if (transcript.trim()) {
        fd.append("transcript_text", transcript.trim());
        fd.append("transcript_source", transcriptSource);
      }
      await emergencyOrchApi.uploadAudioIncident(c.id, fd);
      setAudioBlob(null);
      setAudioPreviewUrl(null);
      setTranscript("");
      setOkMsg("Voice incident audio uploaded to emergency timeline.");
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to upload voice recording");
    } finally {
      setUploadingAudio(false);
    }
  }

  return (
    <div className="card p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-display text-lg font-bold text-navy-900">Incident Description & Voice Capture</h2>
          <p className="text-xs text-navy-900/60">
            Describe symptoms, consciousness, trauma, or timeline events for receiving clinicians.
          </p>
        </div>
      </div>

      {error && <Banner>{error}</Banner>}
      {okMsg && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          {okMsg}
        </div>
      )}

      {canReport && (
        <div className="space-y-3">
          <form onSubmit={handleSubmitText} className="flex gap-2">
            <input
              className="input text-xs flex-1"
              placeholder="Add incident note (e.g. Slurred speech started 15 mins ago, alert and breathing)…"
              value={textInput}
              onChange={(e) => setTextInput(e.target.value)}
            />
            <button type="submit" disabled={submittingText || !textInput.trim()} className="btn-primary text-xs shrink-0">
              {submittingText ? "Sending…" : "Post Note"}
            </button>
          </form>

          {/* Voice Recording Section */}
          <div className="rounded-lg border border-navy-900/10 bg-navy-900/[0.02] p-3 space-y-2.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-navy-900">🎙️ Optional Voice Incident Recording</span>
              <div className="flex gap-2">
                {!recording ? (
                  <button type="button" onClick={startVoiceRecording} className="btn-secondary !py-1 !px-2.5 text-xs">
                    Start Recording
                  </button>
                ) : (
                  <button type="button" onClick={stopVoiceRecording} className="btn-danger !py-1 !px-2.5 text-xs">
                    ⏹ Stop Recording
                  </button>
                )}
              </div>
            </div>

            {recording && <p className="text-coral-700 font-semibold animate-pulse">Recording microphone audio…</p>}

            {audioBlob && (
              <div className="space-y-2 pt-2 border-t border-navy-900/10">
                {audioPreviewUrl && <audio controls src={audioPreviewUrl} className="w-full h-9" />}
                <textarea
                  className="input text-xs"
                  rows={2}
                  placeholder="Optional transcript (auto-filled if browser speech recognition is available, or enter manually; leave blank if unavailable)…"
                  value={transcript}
                  onChange={(e) => {
                    setTranscript(e.target.value);
                    setTranscriptSource("MANUAL_USER_ENTERED");
                  }}
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setAudioBlob(null);
                      setAudioPreviewUrl(null);
                      setTranscript("");
                    }}
                    className="btn-secondary !py-1 !px-2.5 text-xs"
                  >
                    Discard
                  </button>
                  <button type="button" onClick={handleUploadVoiceIncident} disabled={uploadingAudio} className="btn-primary !py-1 !px-3 text-xs">
                    {uploadingAudio ? "Uploading…" : "Save Voice Incident"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Incident History List */}
      <div className="space-y-2 max-h-60 overflow-y-auto pt-2 border-t border-navy-900/10">
        {incidents.map((inc) => (
          <div key={inc.id} className="rounded-lg border border-navy-900/10 bg-white p-2.5 text-xs space-y-1">
            <div className="flex flex-wrap justify-between gap-2 text-[10px] text-navy-900/55">
              <span className="font-bold uppercase">
                {inc.reporter_type} · {inc.report_type}
                {inc.transcription_status && inc.transcription_status !== "NONE"
                  ? ` · Transcript: ${inc.transcription_status} (${inc.transcription_provenance || "UNKNOWN"})`
                  : ""}
              </span>
              <span>{timeAgo(inc.received_at)}</span>
            </div>
            <p className="text-navy-900 whitespace-pre-wrap">{inc.reported_text}</p>
            {inc.audio_download_path && (
              <p className="text-[10px] text-teal-700 font-medium">
                🔊 Stored audio attachment ({inc.audio_mime_type || "audio"})
              </p>
            )}
          </div>
        ))}
        {!incidents.length && <p className="text-xs text-navy-900/50 italic">No incident updates submitted yet.</p>}
      </div>
    </div>
  );
}
