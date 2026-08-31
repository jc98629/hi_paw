import type { Action, Gender, MvpState, Tab } from "@/lib/mvp/types";
import { TAB_LABELS } from "@/lib/mvp/reducer";

export function avatar(gender: Gender): string {
  return gender === "male" ? "👨🏻" : "👩🏻";
}

export function Topbar({ state }: { state: MvpState }) {
  return (
    <div className="mvp-topbar">
      <div className="couple">
        <span className="mvp-mini-avatar">{avatar(state.viewer.gender)}</span>
        <span className="mvp-small">
          <b>{state.viewer.nickname}</b>
          <br />
          <span className="mvp-muted">与 {state.partner.nickname}</span>
        </span>
      </div>
      <span className="mvp-pill">💜 {state.intimacy}</span>
    </div>
  );
}

const TABS: Array<{ key: Tab; icon: string; label: string }> = [
  { key: "home", icon: "🏡", label: "家园" },
  { key: "messages", icon: "💬", label: "消息" },
  { key: "tasks", icon: "🗒️", label: "任务" },
  { key: "profile", icon: "👤", label: "我的" },
];

export function BottomTabs({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  return (
    <nav className="mvp-bottom-tabs">
      {TABS.map((tab) => (
        <button
          key={tab.key}
          type="button"
          className={`mvp-tab ${state.activeTab === tab.key ? "active" : ""}`}
          onClick={() => dispatch({ type: "NAV_TAB", tab: tab.key })}
        >
          <span>{tab.icon}</span>
          {TAB_LABELS[tab.key]}
        </button>
      ))}
    </nav>
  );
}
