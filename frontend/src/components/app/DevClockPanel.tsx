"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * 测试时钟面板：仅在后端启用 HIPAW_ENABLE_DEV_CLOCK=1（返回 /dev/clock）时出现。
 * 生产环境该接口 404，面板不会渲染。用于把三日孵化压缩进人工验收。
 */
export function DevClockPanel({ onClockChanged }: { onClockChanged: () => void }) {
  const [now, setNow] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/v1/dev/clock", { credentials: "include" });
      if (!response.ok) return;
      const body = (await response.json()) as { now?: string };
      if (typeof body.now === "string") setNow(body.now);
    } catch {
      // 接口不存在（生产）时静默隐藏面板。
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  if (now === null) return null;

  async function advanceDay() {
    const moved = new Date(new Date(now as string).getTime() + 24 * 60 * 60 * 1000);
    await fetch("/api/v1/dev/clock", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ now: moved.toISOString() }),
    });
    await refresh();
    onClockChanged();
  }

  return (
    <div
      className="hp-devclock"
      style={{
        position: "fixed",
        zIndex: 55,
        right: 10,
        top: 8,
        display: "flex",
        alignItems: "center",
        gap: 6,
        padding: "6px 8px",
        borderRadius: 12,
        background: "#433858",
        color: "#ffe3a8",
        fontSize: 11,
        fontWeight: 700,
      }}
    >
      <span>⏱ 测试时钟</span>
      <button
        type="button"
        onClick={() => void advanceDay()}
        data-testid="dev-advance-day"
        style={{
          border: 0,
          borderRadius: 9,
          padding: "4px 8px",
          background: "#8b71d9",
          color: "white",
          fontSize: 11,
          fontWeight: 800,
          cursor: "pointer",
        }}
      >
        +1 天
      </button>
    </div>
  );
}
