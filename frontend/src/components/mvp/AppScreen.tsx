import { useEffect, useRef, useState } from "react";
import { EVENTS } from "@/lib/mvp/reducer";
import type { Action, ChatMessage, MvpState } from "@/lib/mvp/types";
import { avatar, BottomTabs, Topbar } from "./AppShell";
import { Room } from "./Room";

export function AppScreen({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  const body =
    state.activeTab === "home" ? (
      <HomeTab state={state} dispatch={dispatch} />
    ) : state.activeTab === "messages" ? (
      <MessagesTab state={state} dispatch={dispatch} />
    ) : state.activeTab === "tasks" ? (
      <TasksTab state={state} dispatch={dispatch} />
    ) : (
      <ProfileTab state={state} dispatch={dispatch} />
    );

  return (
    <div className="mvp-screen with-tabs">
      {state.lastError ? <div className="mvp-error-toast">{state.lastError}</div> : null}
      {body}
      <BottomTabs state={state} dispatch={dispatch} />
    </div>
  );
}

function HomeTab({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  const hatched = state.petStage === "hatched";
  const dayEvent = EVENTS[state.journeyDay];

  return (
    <>
      <Topbar state={state} />
      <Room state={state} />
      {hatched ? (
        <PostHatchHome state={state} dispatch={dispatch} />
      ) : (
        <div className="mvp-card mvp-event-card">
          <div className="mvp-eyebrow">Day {state.journeyDay} · {dayEvent.title}</div>
          <h3>{dayEvent.prompt}</h3>
          <p className="mvp-muted mvp-small">{dayEvent.reward}</p>
          <div className="mvp-progress">
            <i
              style={{
                width: `${state.currentEvent.completed ? 100 : state.currentEvent.myDone ? 50 : 8}%`,
              }}
            />
          </div>
          <div className="mvp-relay">
            <div className={`person ${state.currentEvent.myDone ? "done" : ""}`}>
              {state.currentEvent.myDone ? "✓ 已完成" : "我来回答"}
            </div>
            <div className="arrow">→</div>
            <div className={`person ${state.currentEvent.partnerDone ? "done" : ""}`}>
              {state.currentEvent.partnerDone ? "✓ TA 完成" : "等待 TA"}
            </div>
          </div>
          {!state.currentEvent.myDone ? (
            <button type="button" className="mvp-btn" onClick={() => dispatch({ type: "MY_CONTRIBUTE" })}>
              完成我的贡献
            </button>
          ) : !state.currentEvent.partnerDone ? (
            <button type="button" className="mvp-btn secondary" onClick={() => dispatch({ type: "PARTNER_CONTRIBUTE" })}>
              模拟 TA 稍后完成
            </button>
          ) : state.journeyDay < 3 ? (
            <button type="button" className="mvp-btn" onClick={() => dispatch({ type: "NEXT_EVENT" })}>
              进入下一天
            </button>
          ) : (
            <button type="button" className="mvp-btn" onClick={() => dispatch({ type: "HATCH" })}>
              揭晓我们的宠物
            </button>
          )}
        </div>
      )}
    </>
  );
}

function PostHatchHome({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  const [name, setName] = useState("Mochi");

  function propose(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    dispatch({ type: "PROPOSE_NAME", name });
  }

  if (!state.petName) {
    return (
      <div className="mvp-card">
        <div className="mvp-eyebrow">孵化成功</div>
        <h2>它是一只温暖又好奇的小家伙</h2>
        <div className="mvp-trait-row">
          <span className="mvp-trait">☀️ 温暖 {state.traits.warm}</span>
          <span className="mvp-trait">✨ 好奇 {state.traits.curious}</span>
        </div>
        {state.proposedName ? (
          <>
            <div className="mvp-success">已提议「{state.proposedName}」，等待 TA 确认。</div>
            <button
              type="button"
              className="mvp-btn"
              style={{ marginTop: 12 }}
              onClick={() => dispatch({ type: "CONFIRM_NAME" })}
            >
              模拟 TA 确认名字
            </button>
          </>
        ) : (
          <form onSubmit={propose}>
            <div className="mvp-field">
              <label htmlFor="mvp-pet-name">一起给它取个名字</label>
              <input
                id="mvp-pet-name"
                className="mvp-input"
                value={name}
                onChange={(event) => setName(event.target.value)}
                maxLength={12}
              />
            </div>
            <button type="submit" className="mvp-btn">向 TA 发起命名</button>
          </form>
        )}
      </div>
    );
  }

  return (
    <div className="mvp-card">
      <div className="mvp-eyebrow">欢迎回家</div>
      <h2>{state.petName} 今天也在等你们</h2>
      <div className="mvp-trait-row">
        <span className="mvp-trait">☀️ 温暖 {state.traits.warm}</span>
        <span className="mvp-trait">✨ 好奇 {state.traits.curious}</span>
      </div>
      <p className="mvp-muted mvp-small">
        去「任务」完成今日共同照顾，或去「消息」@{state.petName}。
      </p>
    </div>
  );
}

function MessagesTab({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  const [text, setText] = useState("");
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [state.messages.length]);

  function send(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    dispatch({ type: "SEND_MESSAGE", text });
    setText("");
  }

  return (
    <>
      <Topbar state={state} />
      <div className="mvp-card mvp-chat">
        <div className="mvp-topbar">
          <h3>和 {state.partner.nickname} 的对话</h3>
          <span className="mvp-pill">
            {state.petStage === "hatched" ? `🐶 ${state.petName || "宠物"}` : "🥚 孵化中"}
          </span>
        </div>
        <div className="mvp-chat-list" ref={listRef}>
          {state.messages.map((message: ChatMessage, index: number) => (
            <div
              key={index}
              className={`mvp-bubble ${
                message.from === "me" ? "me" : message.from === "pet" ? "pet-msg" : "partner"
              }`}
            >
              <small>
                {message.from === "me"
                  ? "我"
                  : message.from === "pet"
                    ? `🐾 ${state.petName || "宠物"}`
                    : state.partner.nickname}
              </small>
              {message.text}
            </div>
          ))}
        </div>
        <form className="mvp-chat-compose" onSubmit={send}>
          <input
            className="mvp-input"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="说点什么…"
            aria-label="消息"
          />
          <button type="submit">发送</button>
        </form>
        <div className="mvp-hint">
          验证边界：普通消息不触发；发送 <b>@{state.petName || "Mochi"}</b> 今晚做什么？触发宠物。
        </div>
      </div>
    </>
  );
}

function TasksTab({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  if (state.petStage !== "hatched") {
    const ev = EVENTS[state.journeyDay];
    return (
      <>
        <Topbar state={state} />
        <div className="mvp-card mvp-task-card">
          <div className="mvp-task-art">🥚✨</div>
          <div className="mvp-task-body">
            <div className="mvp-eyebrow">孵化任务 · Day {state.journeyDay}</div>
            <h2>{ev.title}</h2>
            <p className="mvp-muted">{ev.prompt}</p>
            <div className="mvp-relay">
              <div className={`person ${state.currentEvent.myDone ? "done" : ""}`}>
                {state.currentEvent.myDone ? "✓ 我已完成" : "等待我"}
              </div>
              <div className="arrow">→</div>
              <div className={`person ${state.currentEvent.partnerDone ? "done" : ""}`}>
                {state.currentEvent.partnerDone ? "✓ TA 完成" : "等待 TA"}
              </div>
            </div>
            <button type="button" className="mvp-btn" onClick={() => dispatch({ type: "NAV_TAB", tab: "home" })}>
              前往家园完成
            </button>
          </div>
        </div>
      </>
    );
  }

  return (
    <>
      <Topbar state={state} />
      <div className="mvp-card mvp-task-card">
        <div className="mvp-task-art">🍵💌</div>
        <div className="mvp-task-body">
          <div className="mvp-eyebrow">今日共同任务</div>
          <h2>交换一件小确幸</h2>
          <p className="mvp-muted">
            你们各自留下一件今天值得开心的小事，完成后 {state.petName} 会长大一点。
          </p>
          <div className="mvp-relay">
            <div className={`person ${state.dailyEvent.myDone ? "done" : ""}`}>
              {state.dailyEvent.myDone ? "✓ 我已贡献" : "等待我"}
            </div>
            <div className="arrow">→</div>
            <div className={`person ${state.dailyEvent.partnerDone ? "done" : ""}`}>
              {state.dailyEvent.partnerDone ? "✓ TA 完成" : "等待 TA"}
            </div>
          </div>
          {state.dailyEvent.completed ? (
            <div className="mvp-success">共同完成！亲密度 +12，温暖性格 +5</div>
          ) : !state.dailyEvent.myDone ? (
            <button type="button" className="mvp-btn" onClick={() => dispatch({ type: "MY_CONTRIBUTE" })}>
              提交我的小确幸
            </button>
          ) : (
            <button type="button" className="mvp-btn secondary" onClick={() => dispatch({ type: "PARTNER_CONTRIBUTE" })}>
              模拟 TA 稍后提交
            </button>
          )}
        </div>
      </div>
    </>
  );
}

function ProfileTab({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  return (
    <>
      <Topbar state={state} />
      <div className="mvp-card mvp-profile-head">
        <div className="avatar-pixel">{avatar(state.viewer.gender)}</div>
        <h2>{state.viewer.nickname}</h2>
        <p className="mvp-muted mvp-small">
          与 {state.partner.nickname} 的共同空间 · 匹配码 {state.matchCode}
        </p>
        <div className="mvp-stat-grid">
          <div className="mvp-stat">
            <strong>{state.streak}</strong>
            <span className="mvp-small">共同事件</span>
          </div>
          <div className="mvp-stat">
            <strong>{state.intimacy}</strong>
            <span className="mvp-small">亲密度</span>
          </div>
          <div className="mvp-stat">
            <strong>{state.journeyDay}</strong>
            <span className="mvp-small">相伴天数</span>
          </div>
        </div>
      </div>
      <div className="mvp-card">
        <h3>我们的宠物</h3>
        {state.petStage === "hatched" ? (
          <>
            <p>🐶 <b>{state.petName || "等待共同命名"}</b></p>
            <div className="mvp-trait-row">
              <span className="mvp-trait">温暖 {state.traits.warm}</span>
              <span className="mvp-trait">好奇 {state.traits.curious}</span>
            </div>
          </>
        ) : (
          <p className="mvp-muted mvp-small">宠物尚未孵化，继续完成三天共同事件吧。</p>
        )}
      </div>
      <div className="mvp-card mvp-memory">
        <div className="mvp-eyebrow">Weekly Memory</div>
        <h3>第七天回忆</h3>
        {state.weeklyMemory ? (
          <>
            <h2>{state.weeklyMemory.title}</h2>
            <ul>
              <li>完成 {state.weeklyMemory.completed} 次共同事件</li>
              <li>{state.weeklyMemory.preference}</li>
              <li>{state.weeklyMemory.observation}</li>
              <li>{state.weeklyMemory.suggestion}</li>
            </ul>
          </>
        ) : (
          <>
            <p className="mvp-muted mvp-small">
              把一周的事件、共同偏好和宠物观察整理成可回看的关系记忆。
            </p>
            <button
              type="button"
              className="mvp-btn"
              disabled={state.petStage !== "hatched"}
              onClick={() => dispatch({ type: "GENERATE_WEEKLY" })}
            >
              模拟到第七天并生成
            </button>
          </>
        )}
      </div>
    </>
  );
}
