"use client";

import { AppIcon } from "./AppIcon";
import type { AppIconName } from "./AppIcon";

export type Tab = "home" | "messages" | "tasks" | "profile";

const TABS: Array<{ key: Tab; icon: AppIconName; label: string }> = [
  { key: "home", icon: "home", label: "家园" },
  { key: "messages", icon: "messages", label: "消息" },
  { key: "tasks", icon: "tasks", label: "任务" },
  { key: "profile", icon: "profile", label: "我的" },
];

export function BottomTabs({
  active,
  paired,
  onChange,
}: {
  active: Tab;
  paired: boolean;
  onChange: (tab: Tab) => void;
}) {
  return (
    <nav className="hp-bottom-tabs" aria-label="主导航">
      {TABS.map((tab) => {
        const locked = !paired && (tab.key === "messages" || tab.key === "tasks");
        return (
          <button
            key={tab.key}
            type="button"
            className={`hp-tab ${active === tab.key ? "active" : ""}`}
            aria-current={active === tab.key ? "page" : undefined}
            disabled={locked}
            title={locked ? "完成匹配后开放" : undefined}
            onClick={() => onChange(tab.key)}
          >
            <span className="hp-tab-icon">
              <AppIcon name={tab.icon} />
            </span>
            {tab.label}
          </button>
        );
      })}
    </nav>
  );
}
