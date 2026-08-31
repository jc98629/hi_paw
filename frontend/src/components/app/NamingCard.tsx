"use client";

import { FormEvent, useState } from "react";

import type { AppSnapshot } from "@/lib/api";
import { AvatarArt } from "./Avatars";
import { keepTabFocusInside } from "./dialogFocus";

export type NamingView = "form" | "waiting" | "decision" | "confirmed";

export function HatchReveal({
  state,
  onContinue,
  onDismiss,
}: {
  state: AppSnapshot;
  onContinue: () => void;
  onDismiss: () => void;
}) {
  const traits = state.pet.traits.slice(0, 2);

  return (
    <div
      className="hp-hatch-reveal-overlay"
      role="dialog"
      aria-modal="true"
      aria-label="宠物孵化成功"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onDismiss();
          return;
        }
        keepTabFocusInside(event);
      }}
    >
      <section className="hp-hatch-reveal-card">
        <div className="hp-hatch-reveal-heart" aria-hidden="true">♥</div>
        <h2>小家伙</h2>
        <div className="hp-hatch-reveal-tags" aria-label="宠物性格">
          {traits.map((trait) => <span key={trait.trait}>{trait.label}</span>)}
        </div>
        <div className="hp-hatch-reveal-pet" role="img" aria-label="孵化后的小狗" />
        <div className="hp-hatch-insight">
          <AvatarArt gender={state.viewer.gender} className="hp-hatch-insight-avatar" />
          <div>
            <b>它记住了你们三天的共同选择</b>
            <p>每一次回应都留下了性格线索，之后还会继续和你们一起长大。</p>
          </div>
        </div>
      </section>
      <button type="button" className="hp-hatch-name-btn" onClick={onContinue} autoFocus>
        给它取个名字
      </button>
    </div>
  );
}

export function NamingFlow({
  state,
  view,
  busy,
  onBack,
  onChangeView,
  onPropose,
  onConfirm,
  onReject,
}: {
  state: AppSnapshot;
  view: NamingView;
  busy: boolean;
  onBack: () => void;
  onChangeView: (view: NamingView) => void;
  onPropose: (name: string) => void;
  onConfirm: () => void;
  onReject: () => void;
}) {
  const proposal = state.pet.name_proposal;
  const rejected = state.pet.rejected_proposal;
  const [name, setName] = useState(proposal?.by_me ? proposal.value : "");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const clean = name.trim();
    if (clean) onPropose(clean);
  }

  if (view === "confirmed") {
    return (
      <NamingShell onBack={onBack}>
        <div className="hp-naming-confirmed-mark" aria-hidden="true">✓</div>
        <p className="hp-naming-proposal-label">名字确认成功</p>
        <h1 className="hp-naming-proposed-name">{state.pet.name}</h1>
        <NamingPet />
        <button type="button" className="hp-naming-primary" onClick={onBack}>
          返回共同家园
        </button>
        <p className="hp-naming-confirm-note">双方确认后，正式名字已在家园和消息中生效</p>
      </NamingShell>
    );
  }

  if (view === "waiting" && proposal) {
    return (
      <NamingShell onBack={onBack}>
        <p className="hp-naming-proposal-label">等待 TA 确认</p>
        <h1 className="hp-naming-proposed-name">{proposal.value}</h1>
        <NamingPet />
        <button
          type="button"
          className="hp-naming-secondary"
          onClick={() => onChangeView("form")}
        >
          换一个名字
        </button>
        <div className="hp-naming-status-card" role="status">
          <AvatarArt gender={state.viewer.gender} className="hp-naming-status-avatar" />
          <span>已提交「{proposal.value}」，等待 TA 确认中</span>
        </div>
        <p className="hp-naming-confirm-note">返回家园后，宠物名字会显示为“待确认”</p>
      </NamingShell>
    );
  }

  if (view === "decision" && proposal) {
    return (
      <NamingShell onBack={onBack}>
        <p className="hp-naming-proposal-label">TA 邀请你确认</p>
        <h1 className="hp-naming-proposed-name">{proposal.value}</h1>
        <NamingPet />
        <button
          type="button"
          className="hp-naming-primary"
          disabled={busy}
          onClick={onConfirm}
          data-testid="confirm-name-button"
        >
          {busy ? "正在确认…" : `就叫${proposal.value}`}
        </button>
        <button
          type="button"
          className="hp-naming-secondary hp-naming-reject"
          disabled={busy}
          onClick={onReject}
          data-testid="reject-name-button"
        >
          我想换一个名字
        </button>
        <div className="hp-naming-status-card">
          <AvatarArt gender={state.viewer.gender} className="hp-naming-status-avatar" />
          <span>{proposal.by_nickname} 提议了这个名字，需要你来确认</span>
        </div>
      </NamingShell>
    );
  }

  return (
    <NamingShell onBack={onBack}>
      <h1 className="hp-naming-page-title">一起给它取名</h1>
      <NamingPet />
      <form className="hp-pet-name-form" onSubmit={submit}>
        <label htmlFor="pet-name">你想叫它什么名字？</label>
        <div className="hp-pet-name-input-wrap">
          <input
            id="pet-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={12}
            autoComplete="off"
            placeholder="例如：Mochi"
            autoFocus
          />
          {name ? (
            <button
              type="button"
              className="hp-pet-name-clear"
              onClick={() => setName("")}
              aria-label="清空名字"
            >
              ×
            </button>
          ) : null}
        </div>
        <p className="hp-naming-help">任一方提出，另一方确认后生效</p>
        {rejected ? (
          <p className="hp-naming-rejected-note">
            上一个提议「{rejected.value}」没有通过，换一个你们都喜欢的名字吧。
          </p>
        ) : null}
        <button type="submit" className="hp-naming-primary" disabled={busy || !name.trim()}>
          {busy ? "正在提交…" : "提交名字"}
        </button>
      </form>
      <div className="hp-naming-status-card">
        <AvatarArt gender={state.viewer.gender} className="hp-naming-status-avatar" />
        <span>提交后将等待 TA 确认</span>
      </div>
    </NamingShell>
  );
}

function NamingShell({ onBack, children }: { onBack: () => void; children: React.ReactNode }) {
  return (
    <section className="hp-naming-page" data-testid="naming-card">
      <button type="button" className="hp-naming-back" onClick={onBack} aria-label="返回家园">
        ←
      </button>
      {children}
    </section>
  );
}

function NamingPet() {
  return (
    <div className="hp-naming-pet-wrap">
      <div className="hp-naming-pet-art" role="img" aria-label="你们刚孵化的小狗" />
    </div>
  );
}
