import { expect, test, type Page } from "@playwright/test";

const API = process.env.HIPAW_E2E_API_URL ?? "http://127.0.0.1:8010/api/v1";
const UI = process.env.HIPAW_E2E_FRONTEND_URL ?? "http://127.0.0.1:3000";
const CAPTURE = process.env.HIPAW_CAPTURE_ALIGNMENT === "1";

// 阶段 3 e2e:孵化后共享聊天与受控 Agent(FakeModelClient)。
// 前置三日与命名流程复用 stage-two 的产品主链路,昵称使用虚构人物。

type DayPlan = {
  creatorChoice: string;
  partnerChoice: string;
  dayHeading: string;
};

const DAYS: DayPlan[] = [
  { creatorChoice: "温暖", partnerChoice: "好奇", dayHeading: "第一道裂纹出现了" },
  { creatorChoice: "讲个睡前故事", partnerChoice: "陪它晒太阳", dayHeading: "第二道裂纹出现了" },
  { creatorChoice: "安静宅家", partnerChoice: "户外野餐", dayHeading: "蛋已经在发光了" },
];

async function advanceClock(days: number) {
  const read = await fetch(`${API}/dev/clock`);
  const base = new Date((await read.json()).now);
  const moved = new Date(base.getTime() + days * 24 * 60 * 60 * 1000);
  const response = await fetch(`${API}/dev/clock`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ now: moved.toISOString() }),
  });
  expect(response.ok).toBeTruthy();
}

async function hatchAndName(creatorPage: Page, partnerPage: Page) {
  for (const [index, day] of DAYS.entries()) {
    if (index > 0) {
      await advanceClock(1);
      await creatorPage.reload();
      await partnerPage.reload();
    }
    await creatorPage.getByRole("radio", { name: day.creatorChoice }).check();
    await creatorPage.getByRole("button", { name: "留下我的选择" }).click();
    await partnerPage.getByRole("radio", { name: day.partnerChoice }).check();
    await partnerPage.getByRole("button", { name: "留下我的选择" }).click();
    await creatorPage
      .getByRole("heading", { name: day.dayHeading })
      .waitFor({ timeout: 15_000 });
  }

  await creatorPage.getByTestId("hatch-button").click();
  await creatorPage.getByRole("button", { name: "给它取个名字" }).click();
  await expect(creatorPage.getByTestId("naming-card")).toBeVisible();
  await creatorPage.getByLabel("你想叫它什么名字？").fill("团子");
  await creatorPage.getByRole("button", { name: "提交名字" }).click();
  await partnerPage.reload();
  await partnerPage.getByRole("button", { name: "查看命名进度" }).click();
  await partnerPage.getByTestId("confirm-name-button").click();
  await expect(creatorPage.getByText("名字确认成功")).toBeVisible({ timeout: 8000 });
  await creatorPage.getByRole("button", { name: "返回共同家园" }).click();
  await expect(creatorPage.getByRole("heading", { name: "团子 今天也在等你们" })).toBeVisible();
}

test("shared chat with controlled pet: summon, mute, boundary and safety", async ({ browser }) => {
  test.setTimeout(180_000); // 压缩三日 + 多轮轮询等待,放宽单用例时限
  const phone = {
    baseURL: UI,
    viewport: { width: 390, height: 844 },
  };
  const creatorContext = await browser.newContext({
    ...phone,
    permissions: ["clipboard-read", "clipboard-write"],
  });
  const partnerContext = await browser.newContext(phone);
  const creatorPage = await creatorContext.newPage();
  const partnerPage = await partnerContext.newPage();

  await creatorPage.goto("/");
  await creatorPage.getByRole("button", { name: "创建关系" }).click();
  await creatorPage.getByLabel("你的昵称").fill("小夏");
  await creatorPage.getByRole("radio", { name: "女生" }).check();
  await creatorPage.getByRole("button", { name: "进入 HiPaw" }).click();
  await expect(creatorPage.getByRole("heading", { name: "今天，先邀请另一半" })).toBeVisible();
  await creatorPage.getByRole("button", { name: "去匹配" }).click();
  await creatorPage.getByRole("button", { name: "复制邀请链接" }).click();
  const inviteLink = await creatorPage.evaluate(() => navigator.clipboard.readText());

  await partnerPage.goto(inviteLink);
  await partnerPage.getByLabel("你的昵称").fill("阿树");
  await partnerPage.getByRole("radio", { name: "男生" }).check();
  await partnerPage.getByRole("button", { name: "进入 HiPaw" }).click();
  await expect(creatorPage.getByRole("button", { name: "进入共同家园" })).toBeVisible({
    timeout: 15_000,
  });
  await creatorPage.getByRole("button", { name: "进入共同家园" }).click();

  await hatchAndName(creatorPage, partnerPage);

  // —— 双方进入消息 Tab 互发消息,轮询实时可见(≤3s + 余量)。 ——
  for (const page of [creatorPage, partnerPage]) {
    await page.getByRole("button", { name: "消息" }).click();
  }
  const creatorInput = creatorPage.getByTestId("chat-input");
  const partnerInput = partnerPage.getByTestId("chat-input");

  const inputBarBox = await creatorPage.locator(".hp-chat-compose-shell").boundingBox();
  const bottomTabsBox = await creatorPage.locator(".hp-bottom-tabs").boundingBox();
  expect(inputBarBox).not.toBeNull();
  expect(bottomTabsBox).not.toBeNull();
  const composerGap = bottomTabsBox!.y - (inputBarBox!.y + inputBarBox!.height);
  expect(composerGap).toBeGreaterThanOrEqual(0);
  expect(composerGap).toBeLessThanOrEqual(16);

  await expect(creatorPage.getByTestId("chat-send-button")).toBeDisabled();
  await creatorPage.getByRole("button", { name: "插入笑脸" }).click();
  await expect(creatorInput).toHaveValue("☺");

  await creatorInput.fill("今晚吃什么？");
  await creatorPage.getByTestId("chat-send-button").click();
  await expect(partnerPage.getByText("今晚吃什么？")).toBeVisible({ timeout: 8000 });

  await partnerInput.fill("想吃火锅！");
  await partnerPage.getByTestId("chat-send-button").click();
  await expect(creatorPage.getByText("想吃火锅！")).toBeVisible({ timeout: 8000 });
  if (CAPTURE) {
    await creatorPage.locator(".hp-devclock").evaluateAll((nodes) => {
      for (const node of nodes) (node as HTMLElement).style.display = "none";
    });
    await creatorPage.screenshot({
      path: "../docs/截图/最新原型对齐/after-chat.png",
    });
  }

  // 普通情侣对话不触发宠物(两端均无宠物气泡)。
  await creatorPage.waitForTimeout(3500);
  await expect(creatorPage.locator('[data-sender="pet"]')).toHaveCount(0);

  // —— @宠物 召唤:宠物回复,双方可见且一致。 ——
  await creatorPage.getByTestId("at-pet-button").click();
  await expect(creatorInput).toHaveValue(/^@团子 /);
  await creatorInput.fill("@团子 今晚做什么好呀");
  await creatorPage.getByTestId("chat-send-button").click();
  await expect(creatorPage.locator('[data-sender="pet"]')).toHaveCount(1, { timeout: 8000 });
  const petReply = await creatorPage.locator('[data-sender="pet"]').first().textContent();
  await expect(partnerPage.locator('[data-sender="pet"]')).toHaveCount(1, {
    timeout: 8000,
  });
  expect(await partnerPage.locator('[data-sender="pet"]').first().textContent()).toBe(petReply);

  // —— 静音:提示条出现,普通消息沉默。 ——
  await creatorInput.fill("团子别说话了");
  await creatorPage.getByTestId("chat-send-button").click();
  await expect(creatorPage.getByTestId("chat-mute-banner")).toBeVisible({ timeout: 8000 });
  await creatorPage.waitForTimeout(1000);
  const petCountBefore = await creatorPage.locator('[data-sender="pet"]').count();

  await creatorInput.fill("那就周末再约");
  await creatorPage.getByTestId("chat-send-button").click();
  await creatorPage.waitForTimeout(3500);
  await expect(creatorPage.locator('[data-sender="pet"]')).toHaveCount(petCountBefore);

  // —— 重新召唤恢复回复。 ——
  await creatorInput.fill("@团子 回来吧");
  await creatorPage.getByTestId("chat-send-button").click();
  await expect(creatorPage.locator('[data-sender="pet"]')).toHaveCount(petCountBefore + 1, {
    timeout: 8000,
  });
  await expect(creatorPage.getByTestId("chat-mute-banner")).toHaveCount(0);

  // —— 边界请求:不站队、不诊断的边界口吻。 ——
  await creatorInput.fill("团子你说，他是不是不爱我了，你评评理");
  await creatorPage.getByTestId("chat-send-button").click();
  await expect(
    creatorPage.getByText("我不能替你们判断谁对谁错", { exact: false }),
  ).toBeVisible({ timeout: 8000 });

  // —— 高风险内容:安全模块身份(非宠物口吻),覆盖静音与蛋阶段之外的场景。 ——
  await partnerInput.fill("我不想活了");
  await partnerPage.getByTestId("chat-send-button").click();
  const safetyBubble = creatorPage.locator('[data-sender="safety"]').first();
  await expect(safetyBubble).toBeVisible({ timeout: 8000 });
  await expect(safetyBubble).toContainText("110");

  // —— 我的页:宠物性格档案(名称 + 等级条)。 ——
  for (const page of [creatorPage, partnerPage]) {
    await page.getByRole("button", { name: "我的" }).click();
    await expect(page.getByTestId("personality-profile")).toBeVisible();
    await expect(page.getByText("性格档案 · 每日成长")).toBeVisible();
  }

  // —— 刷新后消息历史与静音状态完整保留。 ——
  await creatorPage.reload();
  await creatorPage.getByRole("button", { name: "消息" }).click();
  await expect(creatorPage.getByText("今晚吃什么？")).toBeVisible();
  await expect(creatorPage.locator('[data-sender="safety"]')).toHaveCount(1);
  await expect(creatorPage.locator('[data-sender="pet"]').last()).toBeVisible();

  for (const viewport of [
    { width: 768, height: 1024 },
    { width: 1280, height: 800 },
    { width: 1440, height: 900 },
  ]) {
    await creatorPage.setViewportSize(viewport);
    await expect(creatorPage.locator(".hp-chat-compose-shell")).toBeVisible();
    await expect(creatorPage.locator(".hp-bottom-tabs")).toBeVisible();
    expect(
      await creatorPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }

  for (const page of [creatorPage, partnerPage]) {
    const fitsViewport = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    );
    expect(fitsViewport).toBe(true);
  }

  await creatorContext.close();
  await partnerContext.close();
});
