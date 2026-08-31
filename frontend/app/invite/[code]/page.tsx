"use client";

import { FormEvent, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { ApiError, Gender, joinPair } from "@/lib/api";
import { ProfileSetupFields } from "@/components/app/ProfileSetupFields";

import "@/styles/hp.css";

export default function JoinPage() {
  const params = useParams<{ code: string }>();
  const router = useRouter();
  const [nickname, setNickname] = useState("");
  const [gender, setGender] = useState<Gender>("male");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const code = params.code.toUpperCase();

  async function handleJoin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await joinPair(code, nickname, gender);
      window.localStorage.removeItem("hipaw_invite_code");
      router.push("/room");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "暂时无法加入，请检查邀请");
      setBusy(false);
    }
  }

  return (
    <main className="hp-entry">
      <div className="hp-entry-screen hp-profile-entry-screen">
        <button type="button" className="hp-entry-back" onClick={() => router.push("/")}>
          <span aria-hidden="true">←</span> 返回
        </button>
        <section className="hp-entry-hero">
          <div className="hp-entry-logo" aria-hidden="true" />
          <h1>先认识一下你</h1>
          <div className="hp-entry-pet" aria-hidden="true" />
        </section>

        <section className="hp-card hp-profile-form-card">
          <div className="hp-eyebrow">接受匹配 · {code}</div>
          <form onSubmit={handleJoin}>
            <ProfileSetupFields
              nickname={nickname}
              gender={gender}
              onNicknameChange={setNickname}
              onGenderChange={setGender}
              autoFocus
            />
            <button type="submit" className="hp-btn" disabled={busy || !nickname.trim()}>
              {busy ? "正在加入…" : "进入 HiPaw"}
            </button>
          </form>
          {error ? <p className="hp-form-error" role="alert">{error}</p> : null}
        </section>
      </div>
    </main>
  );
}
