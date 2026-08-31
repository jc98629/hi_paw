import { expect, test } from "@playwright/test";

const API = process.env.HIPAW_E2E_API_URL ?? "http://127.0.0.1:8010/api/v1";
const UI = process.env.HIPAW_E2E_FRONTEND_URL ?? "http://127.0.0.1:3000";
const CAPTURE = process.env.HIPAW_CAPTURE_ALIGNMENT === "1";

type DayPlan = {
  creatorChoice: string;
  partnerChoice: string;
  dayHeading: string;
};

const DAYS: DayPlan[] = [
  {
    creatorChoice: "温暖",
    partnerChoice: "好奇",
    dayHeading: "第一道裂纹出现了",
  },
  {
    creatorChoice: "讲个睡前故事",
    partnerChoice: "陪它晒太阳",
    dayHeading: "第二道裂纹出现了",
  },
  {
    creatorChoice: "安静宅家",
    partnerChoice: "户外野餐",
    dayHeading: "蛋已经在发光了",
  },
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

test("three compressed days hatch the same pet and naming settles once", async ({ browser }) => {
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
  const profileAvatars = creatorPage.locator(".hp-profile-avatar-art");
  await expect(profileAvatars).toHaveCount(2);
  for (const avatar of await profileAvatars.all()) {
    expect(await avatar.evaluate((node) => getComputedStyle(node).backgroundImage)).toContain("avatars.webp");
  }
  await creatorPage.getByLabel("你的昵称").fill("小袁");
  await creatorPage.getByRole("radio", { name: "女生" }).check();
  await creatorPage.getByRole("button", { name: "进入 HiPaw" }).click();
  await expect(creatorPage.getByRole("heading", { name: "今天，先邀请另一半" })).toBeVisible();
  await creatorPage.getByRole("button", { name: "去匹配" }).click();
  await creatorPage.getByRole("button", { name: "复制邀请链接" }).click();
  const inviteLink = await creatorPage.evaluate(() => navigator.clipboard.readText());

  await partnerPage.goto(inviteLink);
  await partnerPage.getByLabel("你的昵称").fill("阿澄");
  await partnerPage.getByRole("radio", { name: "男生" }).check();
  await partnerPage.getByRole("button", { name: "进入 HiPaw" }).click();
  await expect(creatorPage.getByRole("button", { name: "进入共同家园" })).toBeVisible({
    timeout: 15_000,
  });
  await creatorPage.getByRole("button", { name: "进入共同家园" }).click();
  await expect(creatorPage.getByRole("button", { name: "家园", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );

  for (const [index, day] of DAYS.entries()) {
    if (index > 0) {
      await advanceClock(1);
      await creatorPage.reload();
      await partnerPage.reload();
    }

    await expect(creatorPage.getByText("共同进度 0/2")).toBeVisible();
    await expect(
      creatorPage.getByRole("radio", { name: day.creatorChoice }),
    ).toBeVisible();
    await creatorPage.getByRole("radio", { name: day.creatorChoice }).check();
    await creatorPage.getByRole("button", { name: "留下我的选择" }).click();

    await expect(partnerPage.getByText("共同进度 1/2")).toBeVisible();
    await expect(partnerPage.getByRole("radio", { name: day.partnerChoice })).toBeVisible();
    await partnerPage.getByRole("radio", { name: day.partnerChoice }).check();
    await partnerPage.getByRole("button", { name: "留下我的选择" }).click();

    await expect(creatorPage.getByRole("heading", { name: day.dayHeading })).toBeVisible({
      timeout: 15_000,
    });
    await expect(partnerPage.getByRole("heading", { name: day.dayHeading })).toBeVisible({
      timeout: 15_000,
    });
  }

  // 双方都能看到同一性格标签（数量一致），孵化由一端触发。
  const hatchButton = creatorPage.getByTestId("hatch-button");
  await expect(hatchButton).toBeVisible();
  await hatchButton.click();
  const hatchReveal = creatorPage.getByRole("dialog", { name: "宠物孵化成功" });
  await expect(hatchReveal).toBeVisible();
  expect(await hatchReveal.locator(".hp-hatch-reveal-tags span").count()).toBeGreaterThanOrEqual(2);
  await expect(creatorPage.getByRole("button", { name: "给它取个名字" })).toHaveCSS(
    "color",
    "rgb(255, 255, 255)",
  );
  await expect(creatorPage.getByRole("button", { name: "给它取个名字" })).toBeFocused();
  await creatorPage.keyboard.press("Tab");
  await expect(creatorPage.getByRole("button", { name: "给它取个名字" })).toBeFocused();
  if (CAPTURE) {
    await creatorPage.locator(".hp-devclock").evaluateAll((nodes) => {
      for (const node of nodes) (node as HTMLElement).style.display = "none";
    });
    await creatorPage.screenshot({
      path: "../docs/截图/最新原型对齐/after-hatch.png",
    });
  }
  for (const viewport of [
    { width: 768, height: 1024 },
    { width: 1280, height: 800 },
  ]) {
    await creatorPage.setViewportSize(viewport);
    await expect(hatchReveal).toBeVisible();
    expect(
      await creatorPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
  await creatorPage.setViewportSize({ width: 390, height: 844 });
  await creatorPage.keyboard.press("Escape");
  await expect(hatchReveal).toHaveCount(0);
  await expect(creatorPage.getByRole("button", { name: "家园", exact: true })).toBeFocused();
  await creatorPage.getByRole("button", { name: "给它取个名字" }).click();

  const namingCard = creatorPage.getByTestId("naming-card");
  await expect(namingCard).toBeVisible();

  // 重复孵化请求幂等：另一端再调用 hatch 接口返回 replayed。
  const replay = await partnerPage.request.post("/api/v1/pets/hatch");
  expect(replay.ok()).toBeTruthy();
  expect((await replay.json()).replayed).toBe(true);

  // 共同命名：提案 → 对方否决 → 反提 → 原提案人确认。
  await creatorPage.getByLabel("你想叫它什么名字？").fill("团子");
  await creatorPage.getByRole("button", { name: "提交名字" }).click();
  await expect(creatorPage.getByText("已提交「团子」，等待 TA 确认中")).toBeVisible();

  await partnerPage.reload();
  await partnerPage.getByRole("button", { name: "查看命名进度" }).click();
  await expect(partnerPage.getByText("小袁 提议了这个名字，需要你来确认")).toBeVisible();
  await partnerPage.getByTestId("reject-name-button").click();
  await expect(
    partnerPage.getByText("上一个提议「团子」没有通过，换一个你们都喜欢的名字吧。"),
  ).toBeVisible();

  // 原提案人能看到被否决的记录。
  await creatorPage.reload();
  await creatorPage.getByRole("button", { name: "给它取个名字" }).click();
  await expect(
    creatorPage.getByText("上一个提议「团子」没有通过，换一个你们都喜欢的名字吧。"),
  ).toBeVisible();

  // 否决方反提一个新名字，由原提案人确认。
  await partnerPage.getByLabel("你想叫它什么名字？").fill("年糕");
  await partnerPage.getByRole("button", { name: "提交名字" }).click();
  await expect(partnerPage.getByText("已提交「年糕」，等待 TA 确认中")).toBeVisible();

  await creatorPage.reload();
  await creatorPage.getByRole("button", { name: "查看命名进度" }).click();
  await expect(creatorPage.getByText("阿澄 提议了这个名字，需要你来确认")).toBeVisible();
  await creatorPage.getByTestId("confirm-name-button").click();
  await expect(creatorPage.getByText("名字确认成功")).toBeVisible();
  await creatorPage.getByRole("button", { name: "返回共同家园" }).click();
  await expect(creatorPage.getByRole("heading", { name: "年糕 今天也在等你们" })).toBeVisible();

  // 两端刷新后看到同一宠物与名字，共同互动 3 天。
  await partnerPage.reload();
  await expect(partnerPage.getByRole("heading", { name: "年糕 今天也在等你们" })).toBeVisible();

  // 我的页：性格档案、统计和后端 appearance 与家园一致。
  const homePetClasses = (await creatorPage.locator(".hp-room .hp-pet").getAttribute("class"))?.split(" ") ?? [];
  await expect(creatorPage.locator(".hp-room .hp-pet-image")).toHaveAttribute("src", /puppy\.webp/);
  const appearanceClasses = homePetClasses.filter(
    (className) => className.startsWith("palette-") || className.startsWith("ears-"),
  );
  expect(appearanceClasses).toHaveLength(2);
  await creatorPage.getByRole("button", { name: "我的", exact: true }).click();
  if (CAPTURE) {
    await creatorPage.locator(".hp-devclock").evaluateAll((nodes) => {
      for (const node of nodes) (node as HTMLElement).style.display = "none";
    });
    await creatorPage.screenshot({
      path: "../docs/截图/最新原型对齐/after-profile.png",
    });
  }
  await expect(creatorPage.getByText("共同互动 3 天")).toBeVisible();
  await expect(creatorPage.getByRole("heading", { name: "我们的宠物" })).toBeVisible();
  await expect(creatorPage.getByText("🐾 年糕")).toBeVisible();
  await expect(creatorPage.getByText("已孵化")).toBeVisible();
  for (const className of appearanceClasses) {
    await expect(creatorPage.locator(`.hp-my-profile-pet.${className}`)).toBeVisible();
  }
  await expect(creatorPage.locator(".hp-my-profile-pet .hp-pet-image")).toHaveAttribute("src", /puppy\.webp/);
  for (const viewport of [
    { width: 768, height: 1024 },
    { width: 1280, height: 800 },
  ]) {
    await creatorPage.setViewportSize(viewport);
    await expect(creatorPage.getByTestId("personality-profile")).toBeVisible();
    expect(
      await creatorPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
  await partnerPage.getByRole("button", { name: "我的", exact: true }).click();
  await expect(partnerPage.getByText("共同互动 3 天")).toBeVisible();

  for (const page of [creatorPage, partnerPage]) {
    const fitsViewport = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    );
    expect(fitsViewport).toBe(true);
  }

  await creatorContext.close();
  await partnerContext.close();
});
