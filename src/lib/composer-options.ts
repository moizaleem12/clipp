import type { SelectOption } from "@/src/components/ui/select-menu";
import type { CreationMode } from "@/src/types/project";
import { moods } from "./projects";

export const creationOptions: SelectOption<CreationMode>[] = [
  { value: "highlights", label: "AI Highlights", icon: "scissors" },
  { value: "generate", label: "Video Generation", icon: "film" },
];
export const moodOptions = moods.map(value => ({ value, label: value === "Auto" ? "Auto moments" : value }));
export const ratioOptions = [
  { value: "9:16", label: "9:16" },
  { value: "16:9", label: "16:9" },
  { value: "1:1", label: "1:1" },
];
