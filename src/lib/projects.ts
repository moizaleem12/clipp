import type { Project } from "@/src/types/project";
export const exampleProjects: Project[] = [
  {
    id: "generating-1",
    title: "Cinematic drone glide over Nordic fjord",
    kind: "generate",
    status: "Generating",
    progress: 74,
    artwork: "mountains",
    duration: "Generating…",
    detail: "Text to video · 9:16",
    prompt: "Sweeping aerial 4K shot of deep blue Nordic fjords during golden hour with mist rising from pine forests and smooth cinematic movement.",
    createdAt: "In progress",
  },
  {
    id: "example-1",
    title: "A little further from ordinary",
    kind: "generate",
    status: "Completed",
    artwork: "mountains",
    duration: "0:12",
    detail: "Text to video · 9:16",
    prompt:
      "A quiet alpine lake at sunrise, a tiny cabin on the shore. Slow cinematic camera movement, warm film tones.",
    createdAt: "2m ago",
  },
  {
    id: "example-2",
    title: "The conversations worth keeping",
    kind: "highlights",
    status: "Completed",
    artwork: "studio",
    duration: "2:34:18",
    detail: "12 highlights · Podcast",
    createdAt: "1h ago",
  },
  {
    id: "example-3",
    title: "Somewhere, beyond the familiar",
    kind: "generate",
    status: "Completed",
    artwork: "desert",
    duration: "0:08",
    detail: "Image to video · 16:9",
    prompt:
      "An otherworldly desert with a solitary traveler and a huge sun on the horizon. Gentle wind and a slow tracking shot.",
    createdAt: "Yesterday",
  },
];
export const moods = [
  "Auto",
  "Funny",
  "Exciting",
  "Insights",
  "Reactions",
] as const;
