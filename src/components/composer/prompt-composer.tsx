import { useEffect, useRef, useState } from "react";
import { Icon } from "@/src/components/ui/icon";
import { Button } from "@/src/components/ui/button";
import { SelectMenu } from "@/src/components/ui/select-menu";
import { AttachmentPreview } from "./attachment-preview";
import { creationOptions, moodOptions, ratioOptions } from "@/src/lib/composer-options";
import type { CreationMode, Project } from "@/src/types/project";

type Props = {
  mode: CreationMode;
  onModeChange: (mode: CreationMode) => void;
  onSave: (project: Project) => void;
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
  const [file, setFile] = useState<File | null>(null);
  const [ratio, setRatio] = useState("9:16");
  const [mood, setMood] = useState("Auto");
  const [error, setError] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const highlights = mode === "highlights";

  useEffect(() => {
    if (initialPrompt) setContent(initialPrompt);
  }, [initialPrompt]);

  function submit() {
    const text = content.trim();
    const source = text.match(/https?:\/\/[^\s]+/i)?.[0];
    if (highlights && !source && !file) {
      setError("Paste a video link or add a video to find its highlights.");
      return;
    }
    if (!highlights && !text) {
      setError("Describe the video you want to create.");
      return;
    }
    if (file && !file.type.startsWith(highlights ? "video/" : "image/")) {
      setError(highlights ? "Choose a video file for highlights." : "Choose an image as your generation reference.");
      return;
    }
    const artworkChoices = ["mountains", "studio", "desert"] as const;
    const randomArt = artworkChoices[Math.floor(Math.random() * artworkChoices.length)];

    onSave({
      id: crypto.randomUUID(),
      title: file?.name.replace(/\.[^.]+$/, "") || (highlights ? "Untitled highlights" : text.slice(0, 65)),
      kind: mode,
      status: variant === "bottom" ? "Generating" : "Draft",
      progress: variant === "bottom" ? 12 : undefined,
      artwork: highlights ? "studio" : randomArt,
      duration: variant === "bottom" ? "Generating…" : "Draft",
      detail: highlights ? `${mood} moments · ${ratio}` : `${file ? "Image" : "Text"} to video · ${ratio}`,
      source: file?.name || source,
      prompt: text,
      createdAt: "Just now",
    });

    if (variant === "bottom") {
      setContent("");
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  return (
    <div className={`composer-wrap ${variant === "bottom" ? "composer-bottom-dock" : ""}`}>
      <form className={`prompt-composer ${variant === "bottom" ? "is-bottom-composer" : ""}`} onSubmit={event => { event.preventDefault(); submit(); }}>
        <div className="composer-input-row">
          <AttachmentPreview file={file} onChoose={() => fileInput.current?.click()} onRemove={() => { setFile(null); if (fileInput.current) fileInput.current.value = ""; }} />
          <input ref={fileInput} type="file" className="file-input" tabIndex={-1} aria-hidden="true" accept="image/png,image/jpeg,image/webp,video/mp4,video/quicktime,video/webm" onChange={event => {
            const next = event.target.files?.[0];
            if (!next) return;
            if (!next.type.startsWith("image/") && !next.type.startsWith("video/")) { setError("Choose an image or video file."); return; }
            setFile(next);
            onModeChange(next.type.startsWith("image/") ? "generate" : "highlights");
            setError("");
          }} />
          <textarea autoFocus={Boolean(initialPrompt)} aria-label="Your content" aria-describedby={error ? "composer-error" : (variant === "bottom" ? undefined : "composer-note")} aria-invalid={!!error} value={content} maxLength={4000} onChange={event => { setContent(event.target.value); setError(""); }} placeholder={highlights ? "Paste a video link or add a video. Tell us which moments you’re looking for…" : "Describe your video, or add an image to bring it to life…"} rows={variant === "bottom" ? 2 : undefined} />
        </div>
        <div className="composer-toolbar">
          <div className="composer-options">
            <SelectMenu label="Creation mode" value={mode} options={creationOptions} onChange={next => { onModeChange(next); setFile(null); setError(""); if (fileInput.current) fileInput.current.value = ""; }} />
            {highlights && <SelectMenu label="Highlight mood" value={mood} options={moodOptions} onChange={setMood} />}
            <SelectMenu label="Aspect ratio" value={ratio} options={ratioOptions} onChange={setRatio} align="right" />
          </div>
          <Button type="submit" className="composer-submit">
            {submitLabel || (variant === "bottom" ? "Generate video" : "Create draft")} <Icon name="sparkle" size={16} />
          </Button>
        </div>
      </form>
      {error && <p id="composer-error" className="composer-error" role="alert">{error}</p>}
      {variant !== "bottom" && (
        <p id="composer-note" className="composer-note">Preview mode · Drafts stay in this session. AI processing isn’t connected yet.</p>
      )}
    </div>
  );
}


