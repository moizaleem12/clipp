import { useEffect, useState } from "react";
import { Icon } from "@/src/components/ui/icon";

type Props = {
  file: File | null;
  onChoose: () => void;
  onRemove: () => void;
};

export function AttachmentPreview({ file, onChoose, onRemove }: Props) {
  const [preview, setPreview] = useState<{ file: File; url: string } | null>(null);
  useEffect(() => {
    if (!file?.type.startsWith("image/")) return;
    let cancelled = false;
    const reader = new FileReader();
    reader.onload = () => {
      if (!cancelled && typeof reader.result === "string") {
        setPreview({ file, url: reader.result });
      }
    };
    reader.readAsDataURL(file);
    return () => {
      cancelled = true;
      reader.abort();
    };
  }, [file]);

  if (!file) {
    return <button type="button" className="attach-button" onClick={onChoose} aria-label="Add image or video" title="Add image or video"><Icon name="plus" size={27} /></button>;
  }

  const imageUrl = preview?.file === file ? preview.url : null;
  return (
    <div className="attachment-preview" title={file.name}>
      <button type="button" className="attachment-thumbnail" onClick={onChoose} aria-label={`Replace attachment: ${file.name}`}>
        {imageUrl ? (
          // Local blob URLs are ephemeral previews, not remotely optimized assets.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={imageUrl} alt={`Attached image: ${file.name}`} />
        ) : <Icon name={file.type.startsWith("image/") ? "image" : "film"} size={26} />}
        <span className="attachment-replace-overlay"><Icon name="replace" size={22} /><span>Replace</span></span>
      </button>
      <button type="button" className="attachment-add" onClick={onChoose} aria-label="Choose image or video" title="Choose image or video"><Icon name="plus" size={24} /></button>
      <button type="button" className="attachment-remove" onClick={onRemove} aria-label="Remove attachment" title="Remove attachment"><Icon name="close" size={12} /></button>
    </div>
  );
}

