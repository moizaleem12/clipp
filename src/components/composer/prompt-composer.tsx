import { useRef, useState } from "react";
import { Icon } from "@/src/components/ui/icon";
import { Button } from "@/src/components/ui/button";
import { SelectMenu } from "@/src/components/ui/select-menu";
import { AttachmentPreview } from "./attachment-preview";
import { creationOptions, moodOptions, ratioOptions } from "@/src/lib/composer-options";
import type { BackendAspectRatio, BackendContentStyle } from "@/src/types/api";
import type { CreationMode, Project } from "@/src/types/project";

type Props = {
  mode: CreationMode;
  onModeChange: (mode: CreationMode) => void;
  onSave: (project: Project) => Promise<void> | void;
  variant?: "default" | "bottom";
  submitLabel?: string;
  initialPrompt?: string;
};

export function PromptComposer({
  mode,
  onModeChange,
  onSave,
  variant = "default",
  submitLabel,
  initialPrompt = "",
}: Props) {
  const [content, setContent] = useState(initialPrompt);
  const [prevInitialPrompt, setPrevInitialPrompt] = useState(initialPrompt);
  const [file, setFile] = useState<File | null>(null);
  const [ratio, setRatio] = useState<BackendAspectRatio>("9:16");
  const [mood, setMood] = useState<BackendContentStyle>("Auto");
  const [rightsConfirmed, setRightsConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const highlights = mode === "highlights";

  if (initialPrompt !== prevInitialPrompt) {
    setPrevInitialPrompt(initialPrompt);
    if (initialPrompt) setContent(initialPrompt);
  }

  async function submit() {
    if (submittingRef.current || isSubmitting) return;

    const text = content.trim();
    const source = text.match(/https?:\/\/[^\s]+/i)?.[0];
    if (file) {
      setError(
        "Local file uploads are not supported yet. Please paste a video URL or describe your video in text instead.",
      );
      return;
    }
    if (highlights && !source) {
      setError(
        "Paste a video link (http:// or https://) to find its highlights. Local file uploads are not supported yet.",
      );
      return;
    }
    if (highlights && !rightsConfirmed) {
      setError(
        "Please confirm that you have permission to access and process this video.",
      );
      return;
    }
    if (!highlights && !text) {
      setError("Describe the video you want to create.");
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setError("");

    const artworkChoices = ["mountains", "studio", "desert"] as const;
    const randomArt = artworkChoices[Math.floor(Math.random() * artworkChoices.length)];

    try {
      await onSave({
        id: crypto.randomUUID(),
        title: highlights ? "Untitled highlights" : text.slice(0, 65),
        kind: mode,
        status: "Draft",
        artwork: highlights ? "studio" : randomArt,
        duration: "Draft",
        detail: highlights ? `${mood} moments · ${ratio}` : `Prompt · ${ratio}`,
        source,
        rightsConfirmed: highlights ? rightsConfirmed : false,
        prompt: text,
        aspectRatio: ratio,
        contentStyle: mood,
        createdAt: "Just now",
      });

      if (variant === "bottom") {
        setContent("");
        setFile(null);
        setRightsConfirmed(false);
        if (fileInput.current) fileInput.current.value = "";
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not save project. Please try again.",
      );
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  }

  return (
    <div className={`composer-wrap ${variant === "bottom" ? "composer-bottom-dock" : ""}`}>
      <form className={`prompt-composer ${variant === "bottom" ? "is-bottom-composer" : ""}`} onSubmit={event => { event.preventDefault(); void submit(); }}>
        <div className="composer-input-row">
          <AttachmentPreview file={file} onChoose={() => fileInput.current?.click()} onRemove={() => { setFile(null); if (fileInput.current) fileInput.current.value = ""; }} />
          <input ref={fileInput} type="file" className="file-input" tabIndex={-1} aria-hidden="true" accept="image/png,image/jpeg,image/webp,video/mp4,video/quicktime,video/webm" onChange={event => {
            const next = event.target.files?.[0];
            if (fileInput.current) fileInput.current.value = "";
            if (!next) return;
            setFile(null);
            setError(
              "Local file uploads are not supported yet. Please paste a video URL or describe your video in text instead.",
            );
          }} />
          <textarea autoFocus={Boolean(initialPrompt)} aria-label="Your content" aria-describedby={error ? "composer-error" : (variant === "bottom" ? undefined : "composer-note")} aria-invalid={!!error} value={content} maxLength={4000} disabled={isSubmitting} onChange={event => { setContent(event.target.value); setError(""); }} placeholder={highlights ? "Paste a video link or add a video. Tell us which moments you’re looking for…" : "Describe your video, or add an image to bring it to life…"} rows={variant === "bottom" ? 2 : undefined} />
        </div>
        <div className="composer-toolbar">
          <div className="composer-options">
            <SelectMenu label="Creation mode" value={mode} options={creationOptions} onChange={next => { onModeChange(next); setFile(null); setRightsConfirmed(false); setError(""); if (fileInput.current) fileInput.current.value = ""; }} />
            {highlights && <SelectMenu label="Highlight mood" value={mood} options={moodOptions} onChange={next => setMood(next as BackendContentStyle)} />}
            <SelectMenu label="Aspect ratio" value={ratio} options={ratioOptions} onChange={next => setRatio(next as BackendAspectRatio)} align="right" />
          </div>
          <Button type="submit" className="composer-submit" disabled={isSubmitting}>
            {isSubmitting ? "Saving…" : (submitLabel || (variant === "bottom" ? "Generate video" : "Create draft"))} <Icon name="sparkle" size={16} />
          </Button>
        </div>
        {highlights && (
          <label
            className="composer-note"
            style={{
              display: "flex",
              alignItems: "center",
              gap: "8px",
              marginTop: "14px",
              textAlign: "left",
              cursor: isSubmitting ? "not-allowed" : "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={rightsConfirmed}
              disabled={isSubmitting}
              onChange={event => {
                setRightsConfirmed(event.target.checked);
                setError("");
              }}
            />
            <span>I confirm I have permission or rights to process this video URL.</span>
          </label>
        )}
      </form>
      {error && <p id="composer-error" className="composer-error" role="alert">{error}</p>}
      {variant !== "bottom" && (
        <p id="composer-note" className="composer-note">Preview mode · Drafts stay in this session. AI processing isn’t connected yet.</p>
      )}
    </div>
  );
}


