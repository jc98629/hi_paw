"use client";

import { useReducer } from "react";

import { AccessScreen } from "@/components/mvp/AccessScreen";
import { AppScreen } from "@/components/mvp/AppScreen";
import { Inspector } from "@/components/mvp/Inspector";
import { JoinCodeScreen } from "@/components/mvp/JoinCodeScreen";
import { ProfileScreen } from "@/components/mvp/ProfileScreen";
import { WaitingScreen } from "@/components/mvp/WaitingScreen";
import { WelcomeScreen } from "@/components/mvp/WelcomeScreen";
import { initialState, mvpReducer } from "@/lib/mvp/reducer";

import "./mvp.css";

export default function MvpPage() {
  const [state, dispatch] = useReducer(mvpReducer, undefined, initialState);

  const screen =
    state.screen === "access" ? (
      <AccessScreen dispatch={dispatch} />
    ) : state.screen === "welcome" ? (
      <WelcomeScreen state={state} dispatch={dispatch} />
    ) : state.screen === "profile" ? (
      <ProfileScreen state={state} dispatch={dispatch} />
    ) : state.screen === "join-code" ? (
      <JoinCodeScreen dispatch={dispatch} />
    ) : state.screen === "waiting" ? (
      <WaitingScreen state={state} dispatch={dispatch} />
    ) : (
      <AppScreen state={state} dispatch={dispatch} />
    );

  return (
    <div className="mvp">
      <div className="mvp-banner">
        <b>交互验证原型</b>
        <span>· 所有关系、Agent 回复和进度仅保存在当前页面内存中</span>
      </div>
      <main className="mvp-workspace">
        <section className="mvp-phone-wrap" aria-label="HiPaw 手机原型">
          <div className="mvp-phone">
            <div className="mvp-app">{screen}</div>
          </div>
        </section>
        <Inspector state={state} dispatch={dispatch} />
      </main>
    </div>
  );
}
