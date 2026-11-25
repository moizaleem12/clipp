# Cliploom

A prompt-first Next.js creator workspace using the supplied semantic light/dark design tokens.

## Development

- `npm run dev` — development server
- `npm run build` — production build
- `npx tsc --noEmit` — TypeScript validation

## Structure

```text
app/                         Route entry points and root layout
src/
  components/
    composer/                Inline content input, attachment and creation controls
    dashboard/               Workspace view and session state
    layout/                  Minimal theme control
    sidebar/                 Collapsed navigation rail with expand/collapse control
    projects/                Separate project library and project cards
    ui/                      Shared button, icon and accessible dialog
  lib/projects.ts            Sample projects and highlight moods
  styles/tokens.css          Supplied semantic tokens and Tailwind mappings
  styles/workspace.css       Component stylesheet entry point
  styles/composer.css        Prompt composer styling
  types/project.ts           Shared project types
public/art/                  Local illustrative project artwork
```

## User flow

The home screen contains only a heading and an inline prompt composer. Add a video link or select a file with the plus button. Choose AI highlights or Video generation, optionally adjust the mood/aspect ratio, and create a draft. Project names are derived automatically so no setup dialog is needed. Projects are accessed through their own navigation item. The sidebar starts collapsed on desktop and mobile and expands on demand.

## Preview scope

Navigation, search/filtering, themes, input validation, and session drafts work locally. Drafts reset on refresh. Selected files are referenced by name only and are not uploaded. Example project artwork does not represent playable videos. AI generation, extraction, permanent storage, and authentication are not connected.

## Video preview interactions

`src/components/media/video-preview.tsx` handles real video playback, poster fallbacks, muted looping previews, reduced-motion preferences, and playback cleanup. `src/components/generate/studio-video-card.tsx` reveals the prompt strip on hover/focus and opens the viewer. `src/components/media/video-detail-dialog.tsx` provides an animated, accessible expanded player with prompt copy/reuse and video download.

Use **Import video** in the studio toolbar to test this flow with a local video. Imported videos use session-only object URLs and are not uploaded. The `Project.videoUrl` and `Project.posterUrl` fields are integration points for future generated media. Artwork-only projects explicitly display a no-video-yet state.
