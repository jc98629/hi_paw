import { SCENARIO_DESCRIPTIONS, SCENARIO_NAMES } from "@/lib/mvp/reducer";
import type { Action, MvpState } from "@/lib/mvp/types";

const FREE_ACTIONS: Array<{ label: string; action: Action }> = [
  { label: "生成内测码", action: { type: "ACCESS" } },
  { label: "模拟 TA 加入", action: { type: "PARTNER_JOINED" } },
  { label: "我贡献", action: { type: "MY_CONTRIBUTE" } },
  { label: "TA 贡献", action: { type: "PARTNER_CONTRIBUTE" } },
  { label: "下一天", action: { type: "NEXT_EVENT" } },
  { label: "立即尝试孵化", action: { type: "HATCH" } },
  { label: "确认命名", action: { type: "CONFIRM_NAME" } },
  { label: "生成周回忆", action: { type: "GENERATE_WEEKLY" } },
];

export function Inspector({
  state,
  dispatch,
}: {
  state: MvpState;
  dispatch: (action: Action) => void;
}) {
  const snapshot: Array<[string, string | number]> = [
    ["screen", state.screen],
    ["pairStatus", state.pairStatus],
    ["activeTab", state.activeTab],
    ["journeyDay", state.journeyDay],
    ["petStage", state.petStage],
    ["petName", state.petName || "—"],
    ["intimacy", state.intimacy],
    ["lastError", state.lastError || "—"],
  ];

  return (
    <aside className="mvp-inspector" aria-label="验证控制台">
      <div className="mvp-inspector-head">
        <div className="mvp-eyebrow">HiPaw MVP Validation</div>
        <h2>产品验证控制台</h2>
        <p className="mvp-muted mvp-small">
          左侧按真实用户路径操作；这里可快速装载场景、模拟异步另一半和检查边界。
        </p>
      </div>
      <div className="mvp-scenario-tabs">
        {SCENARIO_NAMES.map((name) => (
          <button
            key={name}
            type="button"
            onClick={() => dispatch({ type: "LOAD_SCENARIO", name })}
          >
            {name}
          </button>
        ))}
      </div>
      <div className="mvp-inspector-body">
        <section className="mvp-panel wide">
          <h3>
            当前验证场景 <span className="mvp-pill">{state.scenario}</span>
          </h3>
          <p className="mvp-scenario-copy">
            {SCENARIO_DESCRIPTIONS[state.scenario] ?? SCENARIO_DESCRIPTIONS["完整主线"]}
          </p>
        </section>
        <section className="mvp-panel">
          <h3>状态快照</h3>
          <dl className="mvp-state-list">
            {snapshot.map(([key, value]) => (
              <div key={key} style={{ display: "contents" }}>
                <dt>{key}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </section>
        <section className="mvp-panel">
          <h3>自由操作</h3>
          <div className="mvp-action-grid">
            {FREE_ACTIONS.map((item) => (
              <button
                key={item.label}
                type="button"
                onClick={() => dispatch(item.action)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </section>
        <section className="mvp-panel wide">
          <h3>
            动作记录{" "}
            <button
              type="button"
              className="mvp-btn ghost small-btn"
              onClick={() => dispatch({ type: "RESET" })}
            >
              重置原型
            </button>
          </h3>
          <ol className="mvp-log">
            {state.actionLog.map((entry, index) => (
              <li key={index} className={entry.ok ? "" : "reject"}>
                {entry.ok ? "✓" : "×"} {entry.text}
              </li>
            ))}
          </ol>
        </section>
        <section className="mvp-panel wide">
          <div className="mvp-notice">
            <b>范围说明：</b>
            此 HTML 用来验证信息架构、状态流转和产品感觉。现有工程目前仅真实实现「匿名会话、创建/加入关系、一次异步接力、蛋壳首裂」；三日孵化、聊天 Agent、共同命名、孵化后养成与周回忆均为本页模拟。
          </div>
        </section>
      </div>
    </aside>
  );
}
