import type { Action, MvpState } from "@/lib/mvp/types";

export function WaitingScreen({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  function copy() {
    navigator.clipboard?.writeText(state.matchCode);
  }

  return (
    <div className="mvp-screen">
      <div className="mvp-brand" style={{ margin: "28px 0 18px" }}>
        <div className="mvp-brand-mark">💌</div>
        <h2>等待 TA 加入</h2>
        <p>把匹配码发给你的另一半</p>
      </div>
      <div className="mvp-match-code">
        <span className="mvp-muted mvp-small">你们的匹配码</span>
        <strong>{state.matchCode}</strong>
      </div>
      <div className="mvp-stack">
        <button type="button" className="mvp-btn secondary" onClick={copy}>
          复制匹配码
        </button>
        <button type="button" className="mvp-btn" onClick={() => dispatch({ type: "PARTNER_JOINED" })}>
          模拟 TA 已加入
        </button>
      </div>
      <div className="mvp-pulse-dots">
        <i />
        <i />
        <i />
      </div>
      <p className="mvp-muted mvp-small" style={{ textAlign: "center" }}>
        实际产品由服务端实时确认；此处按钮用于原型演示。
      </p>
    </div>
  );
}
