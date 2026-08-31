import { useState } from "react";
import type { Action, Gender, MvpState } from "@/lib/mvp/types";

export function ProfileScreen({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  const [nickname, setNickname] = useState("小可");
  const [gender, setGender] = useState<Gender>(state.viewer.gender);

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    dispatch({ type: "SUBMIT_PROFILE", nickname, gender });
  }

  return (
    <div className="mvp-screen">
      <button type="button" className="mvp-back" onClick={() => dispatch({ type: "BACK_WELCOME" })}>
        ← 返回
      </button>
      <div className="mvp-card" style={{ marginTop: 20 }}>
        <div className="mvp-eyebrow">{state.mode === "creator" ? "创建关系" : "加入关系"}</div>
        <h2>先认识一下你</h2>
        <p className="mvp-muted mvp-small">昵称与头像会显示在你们的共同空间里。</p>
        <form onSubmit={submit}>
          <div className="mvp-field">
            <label htmlFor="mvp-nickname">你的昵称</label>
            <input
              id="mvp-nickname"
              className="mvp-input"
              value={nickname}
              onChange={(event) => setNickname(event.target.value)}
              maxLength={12}
              placeholder="例如：小可"
            />
          </div>
          <div className="mvp-field">
            <label>选择头像</label>
            <div className="mvp-avatar-grid">
              <button
                type="button"
                className={`mvp-avatar-option ${gender === "female" ? "selected" : ""}`}
                onClick={() => setGender("female")}
              >
                <span className="mvp-avatar-pixel">👩🏻</span>
                <b>女生头像</b>
              </button>
              <button
                type="button"
                className={`mvp-avatar-option ${gender === "male" ? "selected" : ""}`}
                onClick={() => setGender("male")}
              >
                <span className="mvp-avatar-pixel">👨🏻</span>
                <b>男生头像</b>
              </button>
            </div>
          </div>
          <button type="submit" className="mvp-btn">
            {state.mode === "creator" ? "生成匹配码" : "加入并进入聊天"}
          </button>
        </form>
      </div>
    </div>
  );
}
