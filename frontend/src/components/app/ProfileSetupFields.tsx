"use client";

import type { Gender } from "@/lib/api";

export function ProfileSetupFields({
  nickname,
  gender,
  onNicknameChange,
  onGenderChange,
  autoFocus = false,
}: {
  nickname: string;
  gender: Gender;
  onNicknameChange: (nickname: string) => void;
  onGenderChange: (gender: Gender) => void;
  autoFocus?: boolean;
}) {
  return (
    <>
      <div className="hp-field">
        <label htmlFor="nickname">你的昵称</label>
        <div className="hp-nickname-input">
          <input
            id="nickname"
            className="hp-input"
            value={nickname}
            onChange={(event) => onNicknameChange(event.target.value)}
            maxLength={12}
            required
            autoFocus={autoFocus}
            placeholder="请输入你的昵称"
          />
          <span aria-hidden="true">{nickname.length}/12</span>
        </div>
      </div>
      <fieldset className="hp-field hp-avatar-field">
        <legend>选择头像</legend>
        <div className="hp-gender-row">
          <label className={`hp-gender-option ${gender === "male" ? "selected" : ""}`}>
            <input
              className="hp-avatar-radio"
              type="radio"
              name="gender"
              value="male"
              checked={gender === "male"}
              onChange={() => onGenderChange("male")}
            />
            <span className="hp-profile-avatar-art male" aria-hidden="true" />
            <b>男生</b>
          </label>
          <label className={`hp-gender-option ${gender === "female" ? "selected" : ""}`}>
            <input
              className="hp-avatar-radio"
              type="radio"
              name="gender"
              value="female"
              checked={gender === "female"}
              onChange={() => onGenderChange("female")}
            />
            <span className="hp-profile-avatar-art female" aria-hidden="true" />
            <b>女生</b>
          </label>
        </div>
      </fieldset>
    </>
  );
}
