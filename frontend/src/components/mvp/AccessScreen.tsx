import type { Action } from "@/lib/mvp/types";

export function AccessScreen({ dispatch }: { dispatch: (action: Action) => void }) {
  return (
    <div className="mvp-screen">
      <div className="mvp-brand">
        <div className="mvp-brand-mark">🐾</div>
        <h1>HiPaw</h1>
        <p>两个人，一只共同长大的 AI 宠物</p>
      </div>
      <div className="mvp-card">
        <div className="mvp-eyebrow">Private Beta</div>
        <h2>生成内测码</h2>
        <p className="mvp-muted mvp-small">点击生成你的专属内测码，开启共同养成。</p>
        <button
          type="button"
          className="mvp-btn"
          onClick={() => dispatch({ type: "ACCESS" })}
        >
          生成内测码
        </button>
      </div>
    </div>
  );
}
