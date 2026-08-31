export type AppIconName =
  | "home"
  | "messages"
  | "tasks"
  | "profile"
  | "week"
  | "memory"
  | "bell"
  | "privacy"
  | "break"
  | "pair";

export function AppIcon({ name }: { name: AppIconName }) {
  const paths: Record<AppIconName, ReactNode> = {
    home: <path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5Z" />,
    messages: (
      <>
        <path d="M4 5h16v12H8l-4 3V5Z" />
        <path d="M8 11h.01M12 11h.01M16 11h.01" />
      </>
    ),
    tasks: (
      <>
        <path d="M8 4h8M9 3v3h6V3M6 5h12a1 1 0 0 1 1 1v15H5V6a1 1 0 0 1 1-1Z" />
        <path d="m8 13 2.5 2.5L16 10" />
      </>
    ),
    profile: (
      <>
        <circle cx="12" cy="8" r="4" />
        <path d="M4.5 21a7.5 7.5 0 0 1 15 0" />
      </>
    ),
    week: (
      <>
        <rect x="3" y="5" width="18" height="16" rx="2" />
        <path d="M7 3v4M17 3v4M3 10h18M8 14h3v3H8z" />
      </>
    ),
    memory: (
      <>
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <circle cx="8" cy="9" r="1.5" />
        <path d="m4 18 5-5 3 3 3-3 5 5" />
      </>
    ),
    bell: <path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9ZM10 21h4" />,
    privacy: (
      <>
        <path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6l-8-3Z" />
        <path d="m9 12 2 2 4-4" />
      </>
    ),
    break: (
      <>
        <path d="M20.8 5.7a5.5 5.5 0 0 0-7.8 0L12 6.8l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 22l8.8-8.5a5.5 5.5 0 0 0 0-7.8Z" />
        <path d="m13 6-3 5 4 2-3 5" />
      </>
    ),
    pair: (
      <>
        <path d="M20.8 5.7a5.5 5.5 0 0 0-7.8 0L12 6.8l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 22l8.8-8.5a5.5 5.5 0 0 0 0-7.8Z" />
        <path d="M12 9v6M9 12h6" />
      </>
    ),
  };

  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      {paths[name]}
    </svg>
  );
}
import type { ReactNode } from "react";
