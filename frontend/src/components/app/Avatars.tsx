import type { Gender } from "@/lib/api";

export function AvatarArt({
  gender,
  className = "",
}: {
  gender: Gender | null | undefined;
  className?: string;
}) {
  const genderClass = gender === "male" ? "male" : gender === "female" ? "female" : "unknown";

  return <span className={`hp-avatar-art ${genderClass} ${className}`.trim()} aria-hidden="true" />;
}
