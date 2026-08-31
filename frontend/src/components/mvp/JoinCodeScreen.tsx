import { useState } from "react";
import type { Action } from "@/lib/mvp/types";

export function JoinCodeScreen({ dispatch }: { dispatch: (action: Action) => void }) {
  const [code, setCode] = useState("827416");

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    dispatch({ type: "ACCEPT_JOIN_CODE", code });
  }

  return (
    <div className="mvp-screen">
      <button type="button" className="mvp-back" onClick={() => dispatch({ type: "BACK_WELCOME" })}>
        ← 返回
      </button>
      <div className="mvp-brand" style={{ marginBottom: 20 }}>
        <div className="mvp-brand-mark">🔗</div>
      </div>
      <div className="mvp-card">
        <div className="mvp-eyebrow">加入关系</div>
        <h2>输入匹配码</h2>
        <p className="mvp-muted mvp-small">向创建关系的 TA 获取 6 位匹配码。</p>
        <form onSubmit={submit}>
          <div className="mvp-field">
            <label htmlFor="mvp-join-code">匹配码</label>
            <input
              id="mvp-join-code"
              className="mvp-input"
              value={code}
              onChange={(event) => setCode(event.target.value)}
              inputMode="numeric"
              maxLength={6}
            />
          </div>
          <button type="submit" className="mvp-btn">下一步</button>
        </form>
      </div>
      <p className="mvp-muted mvp-small" style={{ textAlign: "center" }}>
        原型体验码：827416
      </p>
    </div>
  );
}
