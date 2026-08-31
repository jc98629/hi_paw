"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { AvatarArt } from "@/components/app/Avatars";
import {
  ApiError,
  AppSnapshot,
  ChatMessage,
  fetchChatMessages,
  sendChatMessage,
} from "@/lib/api";

const POLL_INTERVAL_MS = 3000;

type BubbleKind = "mine" | "partner" | "pet" | "safety";

function bubbleKind(message: ChatMessage, viewerRole: string | undefined): BubbleKind {
  if (message.sender_type === "pet") return "pet";
  if (message.sender_type === "safety") return "safety";
  return message.sender_role === viewerRole ? "mine" : "partner";
}

function mergeMessages(previous: ChatMessage[], incoming: ChatMessage[]): ChatMessage[] {
  const byId = new Map<string, ChatMessage>();
  for (const message of [...previous, ...incoming]) byId.set(message.id, message);
  return [...byId.values()].sort((a, b) => timestampValue(a.created_at) - timestampValue(b.created_at));
}

function timestampValue(value: string): number {
  // SQLite 会在重新读取时丢掉时区标记；后端时钟统一为 UTC，因此无偏移量时按 UTC 解释。
  const normalized = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`;
  return new Date(normalized).getTime();
}

function messageTime(value: string): string {
  const date = new Date(timestampValue(value));
  if (Number.isNaN(date.getTime())) return "刚刚";
  return new Intl.DateTimeFormat("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function ChatPanel({
  state,
  onSnapshot,
  onBack,
}: {
  state: AppSnapshot;
  onSnapshot: (snapshot: AppSnapshot) => void;
  onBack: () => void;
}) {
  const petName = state.pet.name ?? "宠物";
  const viewerRole = state.viewer.role;
  const partner = state.pair.members.find((member) => member.role !== viewerRole);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const listRef = useRef<HTMLDivElement | null>(null);
  const lastIdRef = useRef<string | null>(null);
  const shouldStickToBottomRef = useRef(true);

  const pullIncremental = useCallback(async () => {
    try {
      const { messages: fresh } = await fetchChatMessages(lastIdRef.current);
      if (fresh.length === 0) return;
      lastIdRef.current = fresh[fresh.length - 1].id;
      setMessages((previous) =>
        mergeMessages(
          previous.filter((message) => !message.id.startsWith("temp-")),
          fresh,
        ),
      );
      setError("");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) return;
      setError(reason instanceof ApiError ? reason.message : "暂时无法同步消息");
    }
  }, []);

  useEffect(() => {
    void pullIncremental();
  }, [pullIncremental]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!document.hidden && !sending) void pullIncremental();
    }, POLL_INTERVAL_MS);
    const onVisible = () => {
      if (!document.hidden) void pullIncremental();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [pullIncremental, sending]);

  useEffect(() => {
    const list = listRef.current;
    if (list && shouldStickToBottomRef.current) list.scrollTop = list.scrollHeight;
  }, [messages]);

  function submit(formEvent: FormEvent<HTMLFormElement>) {
    formEvent.preventDefault();
    const content = input.trim();
    if (!content || sending) return;
    setSending(true);
    setError("");
    shouldStickToBottomRef.current = true;
    const idempotencyKey = crypto.randomUUID();
    const tempMessage: ChatMessage = {
      id: `temp-${idempotencyKey}`,
      sender_type: "user",
      sender_role: viewerRole,
      sender_nickname: state.viewer.nickname,
      content,
      created_at: new Date().toISOString(),
    };
    setMessages((previous) => [...previous, tempMessage]);
    setInput("");

    void (async () => {
      try {
        const result = await sendChatMessage(content, idempotencyKey);
        setMessages((previous) =>
          mergeMessages(
            previous.filter((message) => message.id !== tempMessage.id),
            result.agent_message
              ? [result.user_message, result.agent_message]
              : [result.user_message],
          ),
        );
        onSnapshot(result.snapshot);
        void pullIncremental();
      } catch (reason) {
        setMessages((previous) => previous.filter((message) => message.id !== tempMessage.id));
        setInput(content);
        setError(reason instanceof ApiError ? reason.message : "发送没有成功，请重试");
      } finally {
        setSending(false);
      }
    })();
  }

  function insertPetMention() {
    setInput((previous) => (previous.startsWith("@") ? previous : `@${petName} ${previous}`));
  }

  function insertEmoji() {
    setInput((previous) => `${previous}☺`);
  }

  function trackScroll() {
    const list = listRef.current;
    if (!list) return;
    shouldStickToBottomRef.current = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
  }

  return (
    <section className="hp-chat-page">
      <header className="hp-chat-header">
        <button type="button" className="hp-chat-back" onClick={onBack} aria-label="返回家园">
          ‹
        </button>
        <div className="hp-chat-title">我、{partner?.nickname ?? "TA"} 和 {petName}</div>
        <div className="hp-chat-pet-badge" role="img" aria-label={`AI 宠物 ${petName}`}>
          <span>AI 宠物</span>
        </div>
      </header>

      {state.pet.is_muted ? (
        <div className="hp-chat-mute-banner" data-testid="chat-mute-banner" role="status">
          宠物已安静下来，@{petName} 可以重新召唤
        </div>
      ) : null}

      <div
        className="hp-chat-list"
        ref={listRef}
        data-testid="chat-messages"
        onScroll={trackScroll}
      >
        {messages.length === 0 ? (
          <div className="hp-chat-empty">
            <div className="hp-chat-empty-paw" aria-hidden="true">🐾</div>
            <p>这里是你们和 {petName} 的共同对话空间。</p>
            <span>普通对话不会被打扰，@{petName} 时它才会加入。</span>
          </div>
        ) : (
          messages.map((message) => {
            const kind = bubbleKind(message, viewerRole);
            const gender = kind === "mine" ? state.viewer.gender : partner?.gender;
            return (
              <article
                key={message.id}
                className={`hp-chat-message ${kind}`}
                data-testid="chat-bubble"
                data-sender={kind}
              >
                {kind === "pet" ? (
                  <div className="hp-chat-avatar hp-chat-pet-avatar" aria-hidden="true" />
                ) : kind === "safety" ? (
                  <div className="hp-chat-avatar hp-chat-safety-avatar" aria-hidden="true">!</div>
                ) : (
                  <AvatarArt gender={gender} className="hp-chat-avatar" />
                )}
                <div className="hp-chat-message-body">
                  <div className="hp-chat-sender">
                    {kind === "mine"
                      ? "我"
                      : kind === "pet"
                        ? petName
                        : kind === "safety"
                          ? message.sender_nickname || "安全提示"
                          : message.sender_nickname || partner?.nickname || "TA"}
                  </div>
                  <div className="hp-bubble"><p>{message.content}</p></div>
                  <div className="hp-chat-meta">
                    <span>{messageTime(message.created_at)}</span>
                    {kind === "mine" ? <span>已发送</span> : null}
                  </div>
                </div>
              </article>
            );
          })
        )}
      </div>

      {error ? <p className="hp-chat-error" role="alert">{error}</p> : null}

      <div className="hp-chat-compose-shell">
        <button
          type="button"
          className="hp-chat-mention"
          onClick={insertPetMention}
          aria-label={`@${petName}`}
          data-testid="at-pet-button"
        >
          @{petName}
        </button>
        <form className="hp-chat-compose" id="chat-form" onSubmit={submit}>
          <input
            className="hp-input"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            maxLength={1000}
            placeholder="说点什么…"
            aria-label="聊天输入"
            data-testid="chat-input"
            autoComplete="off"
          />
          <button type="button" className="hp-chat-emoji" onClick={insertEmoji} aria-label="插入笑脸">
            ☺
          </button>
        </form>
        <button
          type="submit"
          form="chat-form"
          className={`hp-chat-plus${input.trim() ? " ready" : ""}`}
          disabled={sending || !input.trim()}
          aria-label="发送消息"
          data-testid="chat-send-button"
        >
          {sending ? "…" : input.trim() ? "↑" : "+"}
        </button>
      </div>
    </section>
  );
}
