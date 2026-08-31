import { expect, test } from "@playwright/test";

const UI = process.env.HIPAW_E2E_FRONTEND_URL ?? "http://127.0.0.1:3000";
const CAPTURE = process.env.HIPAW_CAPTURE_ALIGNMENT === "1";

test("welcome remains usable at phone, tablet and desktop widths", async ({ page }) => {
  for (const viewport of [
    { width: 390, height: 844 },
    { width: 768, height: 1024 },
    { width: 1280, height: 800 },
    { width: 1440, height: 900 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "一起养大它" })).toBeVisible();
    await expect(page.getByRole("button", { name: "创建关系" })).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
});

test("two independent phones can finish one relay and crack the same egg", async ({
  browser,
}) => {
  const phone = {
    baseURL: UI,
    viewport: { width: 390, height: 844 },
  };
  const creatorContext = await browser.newContext({
    ...phone,
    permissions: ["clipboard-read", "clipboard-write"],
  });
  const partnerContext = await browser.newContext(phone);
  const thirdContext = await browser.newContext(phone);
  const creatorPage = await creatorContext.newPage();
  const partnerPage = await partnerContext.newPage();
  const thirdPage = await thirdContext.newPage();

  await creatorPage.goto("/");
  await expect(creatorPage.getByRole("heading", { name: "一起养大它" })).toBeVisible();
  await creatorPage.getByRole("button", { name: "输入匹配码加入" }).click();
  await expect(creatorPage.getByRole("heading", { name: "输入匹配码" })).toBeVisible();
  await expect(creatorPage.getByRole("button", { name: "下一步" })).toBeDisabled();
  await creatorPage.getByRole("button", { name: "返回" }).click();
  await creatorPage.getByRole("button", { name: "创建关系" }).click();
  if (CAPTURE) {
    await creatorPage.screenshot({
      path: "../docs/截图/最新原型对齐/after-profile-setup.png",
      fullPage: true,
    });
  }
  for (const gender of ["男生", "女生"]) {
    const option = creatorPage.getByRole("radio", { name: gender }).locator("..");
    const avatar = option.locator(".hp-profile-avatar-art");
    await expect(avatar).toBeVisible();
    const box = await avatar.boundingBox();
    expect(box?.width).toBeGreaterThan(80);
    expect(box?.height).toBeGreaterThan(70);
  }
  await creatorPage.getByLabel("你的昵称").fill("小袁");
  await creatorPage.getByRole("button", { name: "进入 HiPaw" }).click();

  await expect(creatorPage.getByRole("heading", { name: "今天，先邀请另一半" })).toBeVisible();
  await expect(creatorPage.getByRole("button", { name: "消息", exact: true })).toBeDisabled();
  await expect(creatorPage.getByRole("button", { name: "任务", exact: true })).toBeDisabled();
  await creatorPage.getByRole("button", { name: "我的", exact: true }).click();
  await expect(creatorPage.getByText("尚未匹配 · 邀请另一半加入共同家园")).toBeVisible();
  await expect(creatorPage.getByText("等待孵化", { exact: true })).toBeVisible();
  await creatorPage.getByRole("button", { name: "去匹配" }).click();
  const matchDialog = creatorPage.getByRole("dialog", { name: "匹配另一半" });
  await expect(matchDialog).toBeVisible();
  await expect(matchDialog.getByRole("button", { name: "关闭" })).toBeFocused();
  await creatorPage.keyboard.press("Escape");
  await expect(matchDialog).toHaveCount(0);
  await expect(creatorPage.getByRole("button", { name: "去匹配" })).toBeFocused();
  await creatorPage.getByRole("button", { name: "去匹配" }).click();
  const inviteCode = await creatorPage.getByTestId("invite-code").textContent();
  await creatorPage.getByRole("button", { name: "复制", exact: true }).click();
  await expect(creatorPage.getByRole("button", { name: "已复制", exact: true })).toBeVisible();
  expect(await creatorPage.evaluate(() => navigator.clipboard.readText())).toBe(inviteCode);
  await creatorPage.getByRole("button", { name: "复制邀请链接" }).click();
  await expect(creatorPage.getByRole("button", { name: "链接已复制" })).toBeVisible();
  const inviteLink = await creatorPage.evaluate(() => navigator.clipboard.readText());

  await partnerPage.goto(inviteLink);
  await partnerPage.getByLabel("你的昵称").fill("阿澄");
  await partnerPage.getByRole("button", { name: "进入 HiPaw" }).click();

  const successDialog = creatorPage.getByRole("dialog", { name: "匹配成功" });
  await expect(successDialog).toBeVisible({
    timeout: 15_000,
  });
  await expect(successDialog.getByRole("button", { name: "进入共同家园" })).toBeFocused();
  await creatorPage.keyboard.press("Escape");
  await expect(successDialog).toHaveCount(0);
  await expect(creatorPage.getByRole("button", { name: "家园", exact: true })).toBeFocused();

  await thirdPage.goto(inviteLink);
  await thirdPage.getByLabel("你的昵称").fill("第三个人");
  await thirdPage.getByRole("button", { name: "进入 HiPaw" }).click();
  await expect(thirdPage.getByText("邀请已失效或不存在", { exact: true })).toBeVisible();

  await creatorPage.reload();
  await expect(creatorPage.getByLabel("双方已匹配")).toBeVisible();
  await expect(creatorPage.locator(".hp-room .hp-egg")).toHaveCSS(
    "background-image",
    /egg-shiba-intact\.webp/,
  );
  await creatorPage.getByRole("button", { name: "任务", exact: true }).click();
  await expect(creatorPage.getByRole("heading", { name: "今日任务" })).toBeVisible();
  await expect(creatorPage.getByRole("button", { name: "开始任务" })).toHaveCSS(
    "color",
    "rgb(255, 255, 255)",
  );
  if (CAPTURE) {
    await creatorPage.locator(".hp-devclock").evaluateAll((nodes) => {
      for (const node of nodes) (node as HTMLElement).style.display = "none";
    });
    await creatorPage.screenshot({
      path: "../docs/截图/最新原型对齐/after-task.png",
    });
  }
  await creatorPage.getByRole("button", { name: "开始任务" }).click();
  await expect(creatorPage.getByRole("radio", { name: "温暖" })).toBeVisible();
  await creatorPage.getByRole("button", { name: "家园", exact: true }).click();
  await creatorPage.getByRole("radio", { name: "温暖" }).check();
  await creatorPage.getByRole("button", { name: "留下我的选择" }).click();
  await expect(creatorPage.getByText("等阿澄接力")).toBeVisible();
  await creatorPage.getByRole("button", { name: "任务", exact: true }).click();
  await creatorPage.getByRole("button", { name: "提醒 TA" }).click();
  await expect(creatorPage.getByText("提醒文案已复制")).toBeVisible();
  await creatorPage.getByRole("button", { name: "家园", exact: true }).click();

  await partnerPage.getByRole("radio", { name: "好奇" }).check();
  await partnerPage.getByRole("button", { name: "留下我的选择" }).click();
  await expect(partnerPage.getByRole("heading", { name: "第一道裂纹出现了" })).toBeVisible();

  await creatorPage.reload();
  await expect(creatorPage.getByRole("heading", { name: "第一道裂纹出现了" })).toBeVisible();
  await expect(creatorPage.locator(".hp-room .hp-egg")).toHaveCSS(
    "background-image",
    /egg-shiba-crack1\.webp/,
  );
  await creatorPage.getByRole("button", { name: "我的", exact: true }).click();
  await expect(creatorPage.getByText("共同互动 1 天")).toBeVisible();
  await expect(creatorPage.getByText("和 阿澄 一起养")).toBeVisible();

  await partnerPage.reload();
  await expect(partnerPage.getByRole("heading", { name: "第一道裂纹出现了" })).toBeVisible();
  await partnerPage.getByRole("button", { name: "我的", exact: true }).click();
  await expect(partnerPage.getByText("和 小袁 一起养")).toBeVisible();

  for (const viewport of [
    { width: 768, height: 1024 },
    { width: 1280, height: 800 },
    { width: 1440, height: 900 },
  ]) {
    await creatorPage.setViewportSize(viewport);
    await creatorPage.getByRole("button", { name: "家园", exact: true }).click();
    await expect(creatorPage.locator(".hp-room")).toBeVisible();
    await creatorPage.getByRole("button", { name: "任务", exact: true }).click();
    await expect(creatorPage.getByRole("heading", { name: "今日任务" })).toBeVisible();
    expect(
      await creatorPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }

  for (const page of [creatorPage, partnerPage, thirdPage]) {
    const fitsViewport = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    );
    expect(fitsViewport).toBe(true);
  }

  await creatorContext.close();
  await partnerContext.close();
  await thirdContext.close();
});
