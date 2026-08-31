import type { MvpState, PetStage } from "@/lib/mvp/types";

export function Room({ state }: { state: MvpState }) {
  const hatched = state.petStage === "hatched";
  const eggClassMap: Record<PetStage, string> = {
    egg: "",
    crack1: "crack1",
    crack2: "crack2",
    ready: "ready",
    hatched: "",
  };
  const eggClass = eggClassMap[state.petStage];

  return (
    <div className="mvp-room">
      <div className="mvp-window" />
      <div className="mvp-plant">🪴</div>
      <div className="mvp-rug" />
      <div className="mvp-nest" />
      {hatched ? (
        <div className="mvp-pet">🐶</div>
      ) : (
        <div className={`mvp-egg ${eggClass}`} />
      )}
      <div className="mvp-room-caption">
        {hatched ? state.petName || "等待命名" : `孵化第 ${state.journeyDay}/3 天`}
      </div>
    </div>
  );
}
