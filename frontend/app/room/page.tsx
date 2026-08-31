"use client";

import {
  FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { useRouter } from "next/navigation";

import { AppIcon } from "@/components/app/AppIcon";
import type { AppIconName } from "@/components/app/AppIcon";
import { AvatarArt } from "@/components/app/Avatars";
import { BottomTabs, Tab } from "@/components/app/BottomTabs";
import { ChatPanel } from "@/components/app/ChatPanel";
import { DevClockPanel } from "@/components/app/DevClockPanel";
import { HomeTab } from "@/components/app/EventCard";
import { HatchReveal, NamingFlow, NamingView } from "@/components/app/NamingCard";
import { PetArt, Room } from "@/components/app/Room";
import { keepTabFocusInside } from "@/components/app/dialogFocus";
import {
  ApiError,
  AppSnapshot,
  confirmPetName,
  contribute,
  getAppState,
  hatchPet,
  proposePetName,
  rejectPetName,
} from "@/lib/api";

import "@/styles/hp.css";

const subscribeToInviteCode = () => () => undefined;
const getInviteCode = () => window.localStorage.getItem("hipaw_invite_code") ?? "";
const getServerInviteCode = () => "";
const MATCH_DIALOG_SESSION_KEY = "hipaw_match_dialog_pair_id";

export default function RoomPage() {
  const router = useRouter();
  const [state, setState] = useState<AppSnapshot | null>(null);
  const [tab, setTab] = useState<Tab>("home");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState<"code" | "link" | null>(null);
  const [matchDialogPairId, setMatchDialogPairId] = useState<string | null>(
    () => typeof window === "undefined"
      ? null
      : window.sessionStorage.getItem(MATCH_DIALOG_SESSION_KEY),
  );
  const [hatchRevealOpen, setHatchRevealOpen] = useState(false);
  const [namingView, setNamingView] = useState<NamingView | null>(null);
  const matchReturnFocusRef = useRef<HTMLElement | null>(null);
  const hatchReturnFocusRef = useRef<HTMLElement | null>(null);
  const inviteCode = useSyncExternalStore(
    subscribeToInviteCode,
    getInviteCode,
    getServerInviteCode,
  );
  const inviteLink = inviteCode ? `/invite/${inviteCode}` : "";

  const load = useCallback(async () => {
    try {
      const snapshot = await getAppState();
      setState(snapshot);
      setError("");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        window.sessionStorage.removeItem(MATCH_DIALOG_SESSION_KEY);
        router.replace("/");
        return;
      }
      setError(reason instanceof ApiError ? reason.message : "暂时无法读取共同状态");
    }
  }, [router]);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  const pollIntervalMs = useMemo(() => {
    if (!state || state.pair.status === "invited") return 5000;
    const event = state.current_event;
    if (event && event.status !== "completed") return 2500;
    if (state.journey?.waiting_next_day_unlock) return 15000;
    if (state.pet.stage === "ready") return 2500;
    if (state.pet.stage === "hatched" && (!state.pet.name || state.pet.name_proposal)) return 2500;
    return 30000;
  }, [state]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!busy) void load();
    }, pollIntervalMs);
    return () => window.clearInterval(timer);
  }, [busy, load, pollIntervalMs]);

  async function run(
    action: () => Promise<{ snapshot: AppSnapshot }>,
    onSuccess?: (snapshot: AppSnapshot) => void,
  ) {
    setBusy(true);
    setError("");
    try {
      const result = await action();
      setState(result.snapshot);
      onSuccess?.(result.snapshot);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "这次操作没有成功，请重试");
      await load();
    } finally {
      setBusy(false);
    }
  }

  function handleContribute(choice: string) {
    const event = state?.current_event;
    if (!event) return;
    void run(() => contribute(event.id, choice, crypto.randomUUID()));
  }

  function openMatch() {
    if (!state) return;
    matchReturnFocusRef.current = document.activeElement as HTMLElement | null;
    window.sessionStorage.setItem(MATCH_DIALOG_SESSION_KEY, state.pair.id);
    setMatchDialogPairId(state.pair.id);
  }

  function restoreDialogFocus(target: HTMLElement | null) {
    window.requestAnimationFrame(() => {
      if (target?.isConnected) {
        target.focus();
        return;
      }
      document.querySelector<HTMLElement>(".hp-tab")?.focus();
    });
  }

  function closeMatch() {
    window.sessionStorage.removeItem(MATCH_DIALOG_SESSION_KEY);
    setMatchDialogPairId(null);
    restoreDialogFocus(matchReturnFocusRef.current);
  }

  function enterMatchedHome() {
    setTab("home");
    closeMatch();
  }

  function handleHatch() {
    hatchReturnFocusRef.current = document.activeElement as HTMLElement | null;
    void run(hatchPet, () => {
      setHatchRevealOpen(true);
      setTab("home");
    });
  }

  function dismissHatch() {
    setHatchRevealOpen(false);
    restoreDialogFocus(hatchReturnFocusRef.current);
  }

  function handlePropose(name: string) {
    void run(() => proposePetName(name), () => setNamingView("waiting"));
  }

  function handleReject() {
    void run(rejectPetName, () => setNamingView("form"));
  }

  function handleConfirm() {
    void run(confirmPetName, () => setNamingView("confirmed"));
  }

  function openNaming() {
    if (!state) return;
    setHatchRevealOpen(false);
    const proposal = state.pet.name_proposal;
    setNamingView(state.pet.name ? "confirmed" : proposal?.by_me ? "waiting" : proposal ? "decision" : "form");
  }

  async function copyInvite(target: "code" | "link") {
    const text = target === "code"
      ? inviteCode
      : new URL(inviteLink, window.location.origin).toString();
    try {
      await navigator.clipboard.writeText(text);
      setCopied(target);
      window.setTimeout(() => setCopied(null), 1800);
    } catch {
      setError("复制失败，请长按匹配码或邀请链接手动复制");
    }
  }

  if (!state) {
    return (
      <main className="hp-app">
        <div className="hp-screen hp-loading-screen" aria-live="polite">
          <div className="hp-loading-egg" aria-hidden="true" />
          <p>正在找到你们的蛋…</p>
          {error ? <p role="alert" className="hp-form-error">{error}</p> : null}
        </div>
      </main>
    );
  }

  const inviteCard = state.pair.status === "invited" ? (
    <div className="hp-card hp-home-action-card hp-invite-card">
      <div className="hp-eyebrow">未匹配 · 共同领养</div>
      <h2>今天，先邀请另一半</h2>
      <p>匹配成功后，一起领取神秘宠物蛋。</p>
      <button type="button" className="hp-btn" onClick={openMatch}>
        去匹配
      </button>
    </div>
  ) : null;
  // Keep the dialog mounted when polling observes the partner joining. This gives
  // the creator an explicit success state and preserves keyboard focus.
  const showMatchModal = matchDialogPairId === state.pair.id;

  const screenClass = namingView
    ? "hp-pet-naming-screen"
    : tab === "home"
      ? "hp-home-screen"
      : tab === "messages"
        ? "hp-messages-screen"
        : tab === "tasks"
          ? "hp-tasks-screen"
          : "hp-profile-screen";

  return (
    <main className="hp-app">
      <DevClockPanel onClockChanged={() => void load()} />
      <div className={`hp-screen with-tabs ${screenClass}`}>
        <div
          className="hp-page-content"
          aria-hidden={showMatchModal || hatchRevealOpen ? true : undefined}
          inert={showMatchModal || hatchRevealOpen ? true : undefined}
        >
          {error ? <div className="hp-error-toast" role="alert">{error}</div> : null}

          {namingView ? (
            <NamingFlow
              state={state}
              view={resolveNamingView(namingView, state)}
              busy={busy}
              onBack={() => setNamingView(null)}
              onChangeView={setNamingView}
              onPropose={handlePropose}
              onConfirm={handleConfirm}
              onReject={handleReject}
            />
          ) : null}

          {!namingView && tab === "home" ? (
            <HomeTab
              state={state}
              busy={busy}
              onContribute={handleContribute}
              onHatch={handleHatch}
              onOpenNaming={openNaming}
              header={<Room state={state} onOpenMatch={openMatch} />}
              waitingCard={inviteCard}
            />
          ) : null}

          {!namingView && tab === "messages" ? (
            <MessagesTab state={state} onSnapshot={setState} onBack={() => setTab("home")} />
          ) : null}

          {!namingView && tab === "tasks" ? (
            <TasksTab
              key={state.current_event?.id ?? state.pet.stage}
              state={state}
              busy={busy}
              onContribute={handleContribute}
              onHatch={handleHatch}
            />
          ) : null}

          {!namingView && tab === "profile" ? (
            <ProfileTab
              state={state}
              onOpenMatch={openMatch}
            />
          ) : null}

          <BottomTabs active={tab} paired={state.pair.status === "active"} onChange={(next) => {
            setNamingView(null);
            setTab(next);
          }} />
        </div>

        {showMatchModal ? (
          <MatchModal
            paired={state.pair.status === "active"}
            inviteCode={inviteCode}
            inviteLink={inviteLink}
            copied={copied}
            onCopyCode={() => void copyInvite("code")}
            onCopyLink={() => void copyInvite("link")}
            onClose={closeMatch}
            onEnterHome={enterMatchedHome}
          />
        ) : null}

        {hatchRevealOpen ? (
          <HatchReveal state={state} onContinue={openNaming} onDismiss={dismissHatch} />
        ) : null}
      </div>
    </main>
  );
}

function MatchModal({
  paired,
  inviteCode,
  inviteLink,
  copied,
  onCopyCode,
  onCopyLink,
  onClose,
  onEnterHome,
}: {
  paired: boolean;
  inviteCode: string;
  inviteLink: string;
  copied: "code" | "link" | null;
  onCopyCode: () => void;
  onCopyLink: () => void;
  onClose: () => void;
  onEnterHome: () => void;
}) {
  const successActionRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (paired) successActionRef.current?.focus();
  }, [paired]);

  return (
    <div className="hp-match-overlay" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <section
        className="hp-match-modal"
        role="dialog"
        aria-modal="true"
        aria-label={paired ? "匹配成功" : "匹配另一半"}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            onClose();
            return;
          }
          keepTabFocusInside(event);
        }}
      >
        <button type="button" className="hp-modal-close" onClick={onClose} aria-label="关闭" autoFocus>×</button>
        {paired ? (
          <div className="hp-match-success" aria-live="polite">
            <div className="hp-match-success-icon" aria-hidden="true">✓</div>
            <h2>匹配成功</h2>
            <p>你们已经进入同一个共同家园，可以一起领取神秘宠物蛋了。</p>
            <button ref={successActionRef} type="button" className="hp-btn" onClick={onEnterHome}>
              进入共同家园
            </button>
          </div>
        ) : (
          <>
            <div className="hp-modal-egg" aria-hidden="true" />
            <h2>匹配成功后领养小宠物蛋</h2>
            <p>把这枚匹配码或邀请链接发给你的另一半。</p>
            <div className="hp-own-code">
              <span>我的匹配码</span>
              <div className="hp-own-code-row">
                <strong data-testid="invite-code">{inviteCode || "读取中"}</strong>
                <button type="button" onClick={onCopyCode} disabled={!inviteCode}>
                  {copied === "code" ? "已复制" : "复制"}
                </button>
              </div>
            </div>
            <label htmlFor="invite-link" className="sr-only">邀请链接</label>
            <input id="invite-link" data-testid="invite-link" value={inviteLink} readOnly className="hp-input" />
            <button type="button" className="hp-btn" onClick={onCopyLink} disabled={!inviteLink}>
              {copied === "link" ? "链接已复制" : "复制邀请链接"}
            </button>
            <p className="hp-credential-note">匹配码只用于建立关系，不是个人内测码或长期登录凭据。</p>
          </>
        )}
      </section>
    </div>
  );
}

function MessagesTab({
  state,
  onSnapshot,
  onBack,
}: {
  state: AppSnapshot;
  onSnapshot: (snapshot: AppSnapshot) => void;
  onBack: () => void;
}) {
  if (state.pet.stage === "hatched") {
    return <ChatPanel state={state} onSnapshot={onSnapshot} onBack={onBack} />;
  }
  return (
    <section className="hp-locked-page">
      <header className="hp-simple-page-header"><h1>消息</h1></header>
      <div className="hp-card hp-locked">
        <span className="hp-locked-egg" aria-hidden="true" />
        <h2>共同聊天还没有开启</h2>
        <p>完成三天共同事件并孵化后，这里会成为你们和它共同的对话空间。</p>
      </div>
    </section>
  );
}

function TasksTab({
  state,
  busy,
  onContribute,
  onHatch,
}: {
  state: AppSnapshot;
  busy: boolean;
  onContribute: (choice: string) => void;
  onHatch: () => void;
}) {
  const event = state.current_event;
  const hatched = state.pet.stage === "hatched";
  const partner = state.pair.members.find((member) => member.role !== state.viewer.role);
  const [taskOpen, setTaskOpen] = useState(false);
  const [choice, setChoice] = useState("");
  const [reminderStatus, setReminderStatus] = useState("");
  const eggClass = petStageClass(state.pet.stage);

  async function remindPartner() {
    const message = `HiPaw 今天的共同任务等你来接力～`;
    try {
      await navigator.clipboard.writeText(message);
      setReminderStatus("提醒文案已复制");
    } catch {
      setReminderStatus("复制失败，请手动提醒 TA 来接力");
    }
  }

  function submit(event_: FormEvent<HTMLFormElement>) {
    event_.preventDefault();
    if (choice) onContribute(choice);
  }

  if (hatched) {
    return (
      <section className="hp-task-page">
        <TaskHeader />
        <section className="hp-today-task-card hp-post-hatch-task">
          <div className="hp-task-hero">
            <div className="hp-task-visual-wrap"><div className="hp-task-main-visual puppy" /></div>
            <div className="hp-task-hero-copy">
              <h2>一起照顾 {state.pet.name ?? "它"}</h2>
              <p>孵化后的每日共同照顾还没有接入正式后端。</p>
            </div>
          </div>
          <div className="hp-task-notice" role="status">每日投喂、提醒与成长任务将在下一阶段开放</div>
        </section>
        <CompletedTasks count={state.journey?.days_settled ?? 0} />
      </section>
    );
  }

  if (!event) {
    return (
      <section className="hp-task-page">
        <TaskHeader />
        <div className="hp-card hp-locked">
          <span className={`hp-locked-egg ${eggClass}`} aria-hidden="true" />
          <h2>今天的任务还没解锁</h2>
          <p>新的共同事件会在下一个自然日到来后出现。</p>
        </div>
      </section>
    );
  }

  const doneCount = Number(event.viewer_contributed) + Number(event.partner_contributed);
  const waitingPartner = event.viewer_contributed && !event.partner_contributed;

  return (
    <section className="hp-task-page">
      <TaskHeader />
      <section className="hp-today-task-card">
        <div className="hp-task-hero">
          <div className="hp-task-visual-wrap">
            <div className={`hp-task-main-visual task-egg ${eggClass}`} />
          </div>
          <div className="hp-task-hero-copy">
            <h2>一起照顾它</h2>
            <p>你们各完成一步，<br />就能让蛋更暖一点</p>
          </div>
        </div>
        <div className="hp-task-progress-row">
          <div className="hp-task-progress-track" role="progressbar" aria-label="今日共同进度" aria-valuemin={0} aria-valuemax={2} aria-valuenow={doneCount}>
            <i style={{ width: `${doneCount * 50}%` }} />
          </div>
          <strong>{doneCount}/2</strong>
        </div>
        <div className="hp-task-people">
          <TaskPerson gender={state.viewer.gender} label="我" done={event.viewer_contributed} />
          <TaskPerson gender={partner?.gender ?? null} label={partner?.nickname ?? "TA"} done={event.partner_contributed} waiting={waitingPartner} />
        </div>

        {!event.viewer_contributed && !taskOpen ? (
          <button type="button" className="hp-task-primary-btn" onClick={() => setTaskOpen(true)}>
            开始任务
          </button>
        ) : null}

        {!event.viewer_contributed && taskOpen ? (
          <form className="hp-task-choice-form" onSubmit={submit}>
            <h3>{event.prompt}</h3>
            <div className="hp-choices" role="radiogroup" aria-label={event.title}>
              {event.choices.map((item) => (
                <label key={item.value} className={`hp-choice ${choice === item.value ? "selected" : ""}`}>
                  <input type="radio" name="task-choice" value={item.value} checked={choice === item.value} onChange={() => setChoice(item.value)} />
                  <span><b>{item.label}</b><span>{item.detail}</span></span>
                </label>
              ))}
            </div>
            <button type="submit" className="hp-task-primary-btn" disabled={!choice || busy}>
              {busy ? "正在留下选择…" : "留下我的选择"}
            </button>
          </form>
        ) : null}

        {waitingPartner ? <div className="hp-task-choice-note"><span>我的部分已经留下</span><span>💌</span></div> : null}
        {event.status === "completed" ? <div className="hp-task-result-note">✓ 今天的共同任务已完成</div> : null}
      </section>

      {waitingPartner ? (
        <>
          <button type="button" className="hp-task-remind-btn" onClick={() => void remindPartner()}>
            提醒 TA
          </button>
          <p className="hp-task-wait-hint" role="status">{reminderStatus || "完成后一起揭晓结果"}</p>
        </>
      ) : null}

      {event.status === "completed" && state.pet.stage === "ready" ? (
        <button type="button" className="hp-task-next-btn" onClick={onHatch} disabled={busy} data-testid="task-hatch-button">
          {busy ? "正在孵化…" : "揭晓我们的宠物"}
        </button>
      ) : event.status === "completed" && state.journey?.waiting_next_day_unlock ? (
        <button type="button" className="hp-task-next-btn" disabled>明天解锁下一步</button>
      ) : null}

      <CompletedTasks count={state.journey?.days_settled ?? 0} />
    </section>
  );
}

function TaskHeader() {
  return (
    <header className="hp-task-page-header">
      <h1>今日任务</h1>
      <button type="button" className="hp-task-calendar" disabled aria-label="任务日历（即将开放）">
        <AppIcon name="week" />
      </button>
    </header>
  );
}

function TaskPerson({
  gender,
  label,
  done,
  waiting = false,
}: {
  gender: AppSnapshot["viewer"]["gender"];
  label: string;
  done: boolean;
  waiting?: boolean;
}) {
  return (
    <div className="hp-task-person-row">
      <AvatarArt gender={gender} className="hp-task-person-avatar" />
      <b>{label}</b>
      <span className={`hp-task-person-state${done ? " done" : waiting ? " waiting" : ""}`}>
        {done ? "已完成" : waiting ? "等待接力" : "待完成"}
      </span>
    </div>
  );
}

function CompletedTasks({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <section className="hp-task-completed-section">
      <h2>已完成</h2>
      <div className="hp-task-completed-list">
        {Array.from({ length: Math.min(count, 3) }, (_, index) => (
          <div className="hp-task-completed-item" key={index}>
            <span className="hp-task-completed-icon" aria-hidden="true">{index === 0 ? "💌" : index === 1 ? "☀️" : "🧺"}</span>
            <span className="hp-task-completed-copy"><b>第 {index + 1} 天共同事件</b><span>双方都已完成</span></span>
            <span className="hp-task-completed-check" aria-label="已完成">✓</span>
          </div>
        ))}
      </div>
    </section>
  );
}

function ProfileTab({
  state,
  onOpenMatch,
}: {
  state: AppSnapshot;
  onOpenMatch: () => void;
}) {
  const pet = state.pet;
  const partner = state.pair.members.find((member) => member.role !== state.viewer.role);
  const paired = state.pair.status === "active";
  const progress = paired ? Math.min((state.journey?.days_settled ?? 0) + 1, 3) : 0;
  const hatched = paired && pet.stage === "hatched";
  const eggClass = petStageClass(pet.stage);
  const petLabel = hatched ? (pet.name ?? (pet.name_proposal ? "待确认" : "等待共同命名")) : "神秘宠物蛋";
  const subtitle = paired
    ? `和 ${partner?.nickname ?? "TA"} 一起养 ${petLabel} · 第 ${progress} 天`
    : "尚未匹配 · 邀请另一半加入共同家园";
  const menuItems: Array<{ icon: AppIconName; label: string; meta: string }> = [
    { icon: "week", label: "我们这一周", meta: paired ? `共同互动 ${state.active_days} 天` : "匹配后开始记录" },
    { icon: "memory", label: "共同记忆", meta: "下一阶段开放" },
    { icon: "bell", label: "通知设置", meta: "下一阶段开放" },
    { icon: "privacy", label: "隐私设置", meta: "功能规划中" },
  ];

  return (
    <section className="hp-my-page">
      <h1 className="hp-my-page-title">我的</h1>
      <div className="hp-my-companion-card">
        <div className="hp-my-owner-row">
          <AvatarArt gender={state.viewer.gender} className="hp-my-user-avatar" />
          <div className="hp-my-owner-copy"><h2>{state.viewer.nickname}</h2><p>{subtitle}</p></div>
          <span className="hp-my-card-heart" aria-hidden="true">♥</span>
        </div>
        <div className="hp-my-card-divider" />
        <div className="hp-my-pet-row">
          <div className={`hp-my-pet-avatar ${hatched ? "hatched" : "egg"}`} aria-hidden="true">
            {hatched ? <PetArt pet={pet} className="hp-my-profile-pet" /> : <span className={`hp-my-pet-egg ${eggClass}`} />}
          </div>
          <div className="hp-my-pet-copy">
            <h3>我们的宠物</h3>
            <p>🐾 <b>{petLabel}</b></p>
            <div className="hp-my-tags">
              <span>{!paired ? "未匹配" : hatched ? "已孵化" : "孵化中"}</span>
              <span>{!paired ? "等待孵化" : hatched ? (pet.traits[0]?.label ?? "共同长大") : `第 ${progress} 天`}</span>
            </div>
          </div>
        </div>
        {hatched && pet.personality ? (
          <div className="hp-personality" data-testid="personality-profile">
            <div className="hp-eyebrow">性格档案 · 每日成长</div>
            {(pet.personality.all_traits.length > 0 ? pet.personality.all_traits : pet.personality.active_traits).map((trait) => {
              const isActive = pet.personality!.active_traits.some((active) => active.name === trait.name);
              return (
                <div className={`hp-trait-level${isActive ? "" : " minor"}`} key={trait.name}>
                  <span className="hp-trait-level-name">{trait.name}{isActive ? <em>主要</em> : null}</span>
                  <span className="hp-level-bar" aria-label={`${trait.name} 等级 ${trait.level}`}>
                    {[1, 2, 3].map((step) => <i key={step} className={step <= trait.level ? "on" : ""} />)}
                  </span>
                </div>
              );
            })}
          </div>
        ) : hatched && pet.traits.length ? (
          <div className="hp-trait-row hp-my-traits">
            {pet.traits.map((trait) => <span key={trait.trait} className="hp-trait">{trait.label} {trait.level}</span>)}
          </div>
        ) : null}
      </div>

      <div className="hp-my-menu-card">
        {menuItems.map((item) => (
          <button type="button" className="hp-my-menu-row" key={item.label} disabled title={item.meta}>
            <span className="hp-my-menu-icon"><AppIcon name={item.icon} /></span>
            <span>{item.label}</span>
            <small>{item.meta}</small>
          </button>
        ))}
      </div>

      {!paired ? (
        <div className="hp-my-match-card">
          <button type="button" className="hp-my-match-row" onClick={onOpenMatch}>
            <span className="hp-my-menu-icon"><AppIcon name="pair" /></span><span>去匹配</span><span aria-hidden="true">›</span>
          </button>
        </div>
      ) : (
        <div className="hp-my-danger-card">
          <button type="button" className="hp-my-match-row" disabled title="解除关系尚未接入正式后端">
            <span className="hp-my-menu-icon"><AppIcon name="break" /></span><span>解除关系</span><small>暂未开放</small>
          </button>
        </div>
      )}
    </section>
  );
}

function petStageClass(stage: AppSnapshot["pet"]["stage"]): string {
  if (stage === "egg_day_1") return "crack1";
  if (stage === "egg_day_2") return "crack2";
  if (stage === "ready") return "ready";
  return "";
}

function resolveNamingView(view: NamingView, state: AppSnapshot): NamingView {
  if (state.pet.name) return "confirmed";
  const proposal = state.pet.name_proposal;
  if (!proposal) return view;
  if (!proposal.by_me) return "decision";
  return view === "form" ? "form" : "waiting";
}
