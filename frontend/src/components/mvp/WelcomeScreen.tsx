import type { Action, MvpState } from "@/lib/mvp/types";

export function WelcomeScreen({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  return (
    <div className="mvp-screen">
      <div className="mvp-brand">
        <div className="mvp-brand-mark">🥚</div>
        <h1>一起养大它</h1>
        <p>每一次回应，都会成为它的一部分</p>
        {state.accessCode ? (
          <p className="mvp-muted mvp-small">你的内测码：{state.accessCode}</p>
        ) : null}
      </div>
      <div className="mvp-stack">
        <button type="button" className="mvp-btn" onClick={() => dispatch({ type: "CHOOSE_MODE", mode: "creator" })}>
          创建关系
        </button>
        <button type="button" className="mvp-btn secondary" onClick={() => dispatch({ type: "CHOOSE_MODE", mode: "joiner" })}>
          输入匹配码加入
        </button>
      </div>
      <div className="mvp-card" style={{ marginTop: 28 }}>
        <h3>三天最小闭环</h3>
        <p className="mvp-muted mvp-small">
          匹配成功 → 异步完成共同事件 → 蛋壳变化 → 孵化 → 共同命名。
        </p>
      </div>
    </div>
  );
}
