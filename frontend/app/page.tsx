"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { ProfileSetupFields } from "@/components/app/ProfileSetupFields";
import { ApiError, Gender, createPair, getAppState } from "@/lib/api";

import "@/styles/hp.css";

type EntryStep = "welcome" | "profile" | "join";

export default function WelcomePage() {
  const router = useRouter();
  const [step, setStep] = useState<EntryStep>("welcome");
  const [nickname, setNickname] = useState("");
  const [gender, setGender] = useState<Gender>("female");
  const [matchCode, setMatchCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getAppState()
      .then(() => router.replace("/room"))
      .catch(() => undefined);
  }, [router]);

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await createPair(nickname, gender);
      if (result.invite_code) {
        window.localStorage.setItem("hipaw_invite_code", result.invite_code);
      }
      router.push("/room");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "暂时无法创建，请稍后再试");
      setBusy(false);
    }
  }

  function openInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanCode = matchCode.trim().toUpperCase();
    if (cleanCode.length !== 8) {
      setError("请输入 8 位匹配码");
      return;
    }
    router.push(`/invite/${cleanCode}`);
  }

  function goTo(nextStep: EntryStep) {
    setError("");
    setStep(nextStep);
  }

  if (step === "welcome") {
    return (
      <main className="hp-entry hp-entry-welcome">
        <div className="hp-entry-screen">
          <section className="hp-welcome-hero">
            <div className="hp-welcome-egg" aria-hidden="true" />
            <h1>一起养大它</h1>
            <p>每一次回应，都会成为它的一部分</p>
          </section>
          <div className="hp-welcome-actions">
            <button type="button" className="hp-btn" onClick={() => goTo("profile")}>
              创建关系
            </button>
            <button
              type="button"
              className="hp-btn secondary"
              onClick={() => goTo("join")}
            >
              输入匹配码加入
            </button>
          </div>
          <section className="hp-card hp-minimum-loop-card" aria-label="三天最小闭环">
            <h2>三天最小闭环</h2>
            <p>匹配成功 → 异步共同事件 → 蛋壳变化 → 孵化 → 共同命名。</p>
          </section>
        </div>
      </main>
    );
  }

  if (step === "join") {
    return (
      <main className="hp-entry">
        <div className="hp-entry-screen hp-join-code-screen">
          <button type="button" className="hp-entry-back" onClick={() => goTo("welcome")}>
            <span aria-hidden="true">←</span> 返回
          </button>
          <section className="hp-join-code-mark" aria-hidden="true">
            <span>♡</span>
          </section>
          <section className="hp-card hp-join-code-card">
            <div className="hp-eyebrow">加入关系</div>
            <h1>输入匹配码</h1>
            <p>向创建关系的 TA 获取 8 位匹配码。</p>
            <form onSubmit={openInvite}>
              <label htmlFor="match-code">匹配码</label>
              <input
                id="match-code"
                className="hp-input"
                value={matchCode}
                onChange={(event) => setMatchCode(event.target.value.toUpperCase())}
                inputMode="text"
                autoComplete="off"
                maxLength={8}
                placeholder="请输入 8 位匹配码"
                autoFocus
              />
              <button type="submit" className="hp-btn" disabled={matchCode.trim().length !== 8}>
                下一步
              </button>
            </form>
            {error ? <p className="hp-form-error" role="alert">{error}</p> : null}
          </section>
        </div>
      </main>
    );
  }

  return (
    <main className="hp-entry">
      <div className="hp-entry-screen hp-profile-entry-screen">
        <button type="button" className="hp-entry-back" onClick={() => goTo("welcome")}>
          <span aria-hidden="true">←</span> 返回
        </button>
        <section className="hp-entry-hero">
          <div className="hp-entry-logo" aria-hidden="true" />
          <h1>先认识一下你</h1>
          <div className="hp-entry-pet" aria-hidden="true" />
        </section>

        <section className="hp-card hp-profile-form-card">
          <form onSubmit={handleCreate}>
            <ProfileSetupFields
              nickname={nickname}
              gender={gender}
              onNicknameChange={setNickname}
              onGenderChange={setGender}
              autoFocus
            />
            <button type="submit" className="hp-btn" disabled={busy || !nickname.trim()}>
              {busy ? "正在准备共同家园…" : "进入 HiPaw"}
            </button>
          </form>
          {error ? <p className="hp-form-error" role="alert">{error}</p> : null}
        </section>
      </div>
    </main>
  );
}
