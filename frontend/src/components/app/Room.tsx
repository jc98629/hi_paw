import Image from "next/image";

import type { AppSnapshot } from "@/lib/api";
import { AvatarArt } from "./Avatars";

export function Room({
  state,
  onOpenMatch,
}: {
  state: AppSnapshot;
  onOpenMatch?: () => void;
}) {
  const { pet, journey } = state;
  const partner = state.pair.members.find((member) => member.role !== state.viewer.role);
  const paired = state.pair.status === "active";
  const hatched = pet.stage === "hatched";
  const eggClass = pet.stage === "egg_day_1"
    ? "crack1"
    : pet.stage === "egg_day_2"
      ? "crack2"
      : pet.stage === "ready"
        ? "ready"
        : "";
  const dayLabel = Math.min((journey?.days_settled ?? 0) + 1, 3);

  return (
    <section className="hp-room" aria-label="共同房间">
      {!paired && onOpenMatch ? (
        <button
          type="button"
          className="hp-room-match-target"
          onClick={onOpenMatch}
          aria-label="打开匹配邀请"
        />
      ) : null}
      {paired && hatched ? (
        <PetArt pet={pet} />
      ) : paired ? (
        <div className={`hp-egg ${eggClass}`} role="img" aria-label="你们的蛋" />
      ) : (
        <p className="hp-empty-nest-note">等待 TA 加入后领取宠物蛋</p>
      )}
      <div className="hp-room-caption">
        {!paired ? "等待匹配" : hatched ? (pet.name ?? "已孵化") : `第 ${dayLabel} 天`}
      </div>
      <div className="hp-room-couple" aria-label={paired ? "双方已匹配" : "等待另一半加入"}>
        <div className="hp-room-person">
          <AvatarArt gender={state.viewer.gender} className="hp-room-person-avatar" />
          <span>我</span>
        </div>
        <div className="hp-room-person">
          {paired ? (
            <AvatarArt gender={partner?.gender} className="hp-room-person-avatar" />
          ) : (
            <span className="hp-room-person-avatar hp-avatar-waiting" aria-hidden="true">
              +
            </span>
          )}
          <span>TA</span>
        </div>
      </div>
    </section>
  );
}

export function PetArt({
  pet,
  className = "",
}: {
  pet: AppSnapshot["pet"];
  className?: string;
}) {
  const palette = pet.appearance?.palette ?? "cream";
  const ears = pet.appearance?.ears ?? "round";

  return (
    <div
      className={`hp-pet palette-${palette} ears-${ears} ${className}`.trim()}
      role="img"
      aria-label="你们的宠物"
    >
      <Image
        className="hp-pet-image"
        src="/hipaw/puppy.webp"
        alt=""
        width={1254}
        height={1254}
        loading="eager"
        draggable={false}
      />
    </div>
  );
}
