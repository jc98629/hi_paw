"use client";

import { FormEvent, useState } from "react";
import type { ReactNode } from "react";

import type { AppSnapshot } from "@/lib/api";

const CRACK_HEADINGS: Record<number, string> = {
  1: "第一道裂纹出现了",
  2: "第二道裂纹出现了",
  3: "蛋已经在发光了",
};

export function HomeTab({
  state,
  busy,
  onContribute,
  onHatch,
  onOpenNaming,
  header,
  waitingCard,
}: {
  state: AppSnapshot;
  busy: boolean;
  onContribute: (choice: string) => void;
  onHatch: () => void;
  onOpenNaming: () => void;
  header?: ReactNode;
  waitingCard?: ReactNode;
}) {
  const hatched = state.pet.stage === "hatched";
  const event = state.current_event;

  return (
    <>
      {header}
      <HomeProgress state={state} />
      {waitingCard}
      {!hatched && event ? (
        <IncubationCard state={state} busy={busy} onContribute={onContribute} onHatch={onHatch} />
      ) : null}
      {hatched ? <HatchedCard state={state} onOpenNaming={onOpenNaming} /> : null}
      {!hatched && !event && state.pair.status === "active" ? (
        <div className="hp-card">
          <div className="hp-eyebrow">共同事件</div>
          <h3>今天的共同事件还没开始</h3>
          <p className="hp-muted hp-small">稍等片刻后刷新页面；三天的共同事件会逐日解锁。</p>
        </div>
      ) : null}
    </>
  );
}

function HomeProgress({ state }: { state: AppSnapshot }) {
  if (state.pair.status === "invited") {
    return (
      <div className="hp-home-progress-card">
        <div className="hp-home-progress-head">
          <span>共同领养进度</span>
          <strong>0/1</strong>
        </div>
        <div
          className="hp-home-progress-track"
          role="progressbar"
          aria-label="共同领养进度"
          aria-valuemin={0}
          aria-valuemax={1}
          aria-valuenow={0}
        >
          <i style={{ width: "4%" }} />
        </div>
      </div>
    );
  }

  if (state.pet.stage === "hatched") {
    return (
      <div className="hp-home-progress-card">
        <div className="hp-home-progress-head">
          <span>共同养成状态</span>
          <strong>已孵化</strong>
        </div>
        <div
          className="hp-home-progress-track"
          role="progressbar"
          aria-label="共同养成状态"
          aria-valuemin={0}
          aria-valuemax={3}
          aria-valuenow={3}
        >
          <i style={{ width: "100%" }} />
        </div>
      </div>
    );
  }

  const event = state.current_event;
  const settled = state.journey?.days_settled ?? 0;
  const eventProgress = event && event.status !== "completed"
    ? [event.viewer_contributed, event.partner_contributed].filter(Boolean).length / 2
    : 0;
  const progress = Math.min(3, settled + eventProgress);

  return (
    <div className="hp-home-progress-card">
      <div className="hp-home-progress-head">
        <span>孵化进度</span>
        <strong>{Math.floor(progress)}/3</strong>
      </div>
      <div
        className="hp-home-progress-track"
        role="progressbar"
        aria-label="孵化进度"
        aria-valuemin={0}
        aria-valuemax={3}
        aria-valuenow={progress}
      >
        <i style={{ width: `${Math.max(4, (progress / 3) * 100)}%` }} />
      </div>
    </div>
  );
}

function IncubationCard({
  state,
  busy,
  onContribute,
  onHatch,
}: {
  state: AppSnapshot;
  busy: boolean;
  onContribute: (choice: string) => void;
  onHatch: () => void;
}) {
  const event = state.current_event;
  const [choice, setChoice] = useState("");

  if (!event) return null;

  const partner = state.pair.members.find((member) => member.role !== state.viewer.role);
  const completed = event.status === "completed";
  const viewerDone = event.viewer_contributed;
  const partnerDone = event.partner_contributed;
  const doneCount = [viewerDone, partnerDone].filter(Boolean).length;
  const progress = completed ? 100 : doneCount * 50;

  function submit(formEvent: FormEvent<HTMLFormElement>) {
    formEvent.preventDefault();
    if (!choice) return;
    onContribute(choice);
  }

  return (
    <div className="hp-card hp-event-card hp-home-action-card">
      <div className="hp-eyebrow">
        Day {event.day_index} · {event.title}
      </div>
      {completed ? (
        <>
          <h2>{CRACK_HEADINGS[event.day_index] ?? "你们的共同事件完成了"}</h2>
          <p className="hp-muted">{event.reward}</p>
          {event.day_index < 3 ? (
            <div className="hp-success">
              今天的心意都留在蛋上了。明天的共同事件将在自然日切换后解锁。
            </div>
          ) : (
            <button
              type="button"
              className="hp-btn"
              disabled={busy}
              onClick={onHatch}
              data-testid="hatch-button"
            >
              {busy ? "正在孵化…" : "揭晓我们的宠物"}
            </button>
          )}
        </>
      ) : (
        <>
          <h3>{event.prompt}</h3>
          <p className="hp-muted hp-small">{event.reward}</p>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              margin: "12px 0 6px",
            }}
          >
            <div
              className="hp-progress"
              style={{ flex: 1 }}
              role="progressbar"
              aria-label="今日共同进度"
              aria-valuemin={0}
              aria-valuemax={2}
              aria-valuenow={doneCount}
            >
              <i style={{ width: `${progress}%` }} />
            </div>
            <span className="hp-small hp-muted" style={{ whiteSpace: "nowrap" }}>
              共同进度 {doneCount}/2
            </span>
          </div>
          <div className="hp-relay">
            <div className={`person ${viewerDone ? "done" : ""}`}>
              {viewerDone ? "✓ 我已完成" : "等待我"}
            </div>
            <div className="arrow" aria-hidden="true">
              →
            </div>
            <div className={`person ${partnerDone ? "done" : ""}`}>
              {partnerDone
                ? `✓ ${partner?.nickname ?? "TA"} 完成`
                : `等${partner?.nickname ?? "TA"}接力`}
            </div>
          </div>
          {!viewerDone ? (
            <form onSubmit={submit}>
              <fieldset>
                <legend className="hp-small hp-muted">
                  选择一个选项，答案不会替对方做决定。
                </legend>
                <div className="hp-choices" role="radiogroup" aria-label={event.title}>
                  {event.choices.map((item) => (
                    <label
                      key={item.value}
                      className={`hp-choice ${choice === item.value ? "selected" : ""}`}
                    >
                      <input
                        type="radio"
                        name="event-choice"
                        value={item.value}
                        checked={choice === item.value}
                        onChange={() => setChoice(item.value)}
                      />
                      <span>
                        <b>{item.label}</b>
                        <span>{item.detail}</span>
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <button type="submit" className="hp-btn" disabled={!choice || busy}>
                {busy ? "正在留下选择…" : "留下我的选择"}
              </button>
            </form>
          ) : (
            <div className="hp-success">你的部分已经留下。对方完成后，这颗蛋才会一起变化。</div>
          )}
        </>
      )}
    </div>
  );
}

function HatchedCard({
  state,
  onOpenNaming,
}: {
  state: AppSnapshot;
  onOpenNaming: () => void;
}) {
  const pet = state.pet;
  if (!pet.name) {
    return (
      <div className="hp-card hp-home-action-card">
        <div className="hp-eyebrow">共同命名</div>
        <h2>{pet.name_proposal ? "宠物名字：待确认" : "它正在等你们一起取名"}</h2>
        <div className="hp-trait-row">
          {pet.traits.map((trait) => (
            <span key={trait.trait} className="hp-trait">
              {trait.label} {trait.level}
            </span>
          ))}
        </div>
        <p>
          {pet.name_proposal
            ? `已提议「${pet.name_proposal.value}」，需要另一方确认后才会生效。`
            : "名字需要一方提出、另一方确认后才会正式生效。"}
        </p>
        <button type="button" className="hp-btn" onClick={onOpenNaming}>
          {pet.name_proposal ? "查看命名进度" : "给它取个名字"}
        </button>
      </div>
    );
  }
  return (
    <div className="hp-card hp-home-action-card">
      <div className="hp-eyebrow">欢迎回家</div>
      <h2>{pet.name} 今天也在等你们</h2>
      <div className="hp-trait-row">
        {pet.traits.map((trait) => (
          <span key={trait.trait} className="hp-trait">
            {trait.label} {trait.level}
          </span>
        ))}
      </div>
      <p className="hp-muted hp-small">
        去「消息」@{pet.name} 和它聊聊，或去「我的」查看它持续变化的性格档案。
      </p>
    </div>
  );
}
