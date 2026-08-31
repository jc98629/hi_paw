import type {
  Action,
  EventState,
  Gender,
  LogEntry,
  Mode,
  MvpState,
  Person,
  PetStage,
  WeeklyMemory,
} from "./types";

export const DEMO_ACCESS_CODE = "HIPAW26";
export const DEMO_MATCH_CODE = "827416";

function randomAccessCode(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  let code = "";
  for (let i = 0; i < 6; i += 1) {
    code += alphabet[Math.floor(Math.random() * alphabet.length)];
  }
  return code;
}

export const EVENTS: Record<
  number,
  { title: string; prompt: string; reward: string }
> = {
  1: { title: "初次认识", prompt: "分享一个最近让你开心的小瞬间", reward: "蛋壳出现第一道裂纹" },
  2: { title: "照顾接力", prompt: "选择一种方式，替对方照顾今天的蛋", reward: "蛋壳出现第二道裂纹" },
  3: { title: "约会偏好", prompt: "选出你更想一起度过的周末", reward: "吸收共同偏好，准备孵化" },
};

export const SCENARIO_DESCRIPTIONS: Record<string, string> = {
  完整主线: "从生成内测码、创建/加入关系开始，走完三日孵化、共同命名、宠物介入、日常任务和周回忆。",
  异步接力: "验证「我先做 → 离开等待 → TA 后做」的核心异步模型，以及重复提交是否被拦截。",
  宠物介入边界: "普通聊天不打扰；只有显式 @Mochi / @宠物 时，宠物 Agent 才进入对话。",
  "非法状态/边界": "故意提前孵化、让 TA 抢跑、重复贡献，确认界面不会进入不一致状态。",
  第七天回忆: "从已孵化且完成一周行为的状态开始，验证周回忆的内容与入口。",
};

export const SCENARIO_NAMES = Object.keys(SCENARIO_DESCRIPTIONS);

export function initialState(): MvpState {
  return {
    screen: "access",
    accessGranted: false,
    accessCode: "",
    mode: null,
    viewer: { nickname: "", gender: "female" },
    partner: { nickname: "TA", gender: "male" },
    pairStatus: "none",
    matchCode: DEMO_MATCH_CODE,
    journeyDay: 1,
    streak: 0,
    petStage: "egg",
    petName: "",
    proposedName: "",
    traits: { warm: 0, curious: 0 },
    intimacy: 0,
    currentEvent: { day: 1, myDone: false, partnerDone: false, completed: false },
    dailyEvent: { day: 0, myDone: false, partnerDone: false, completed: false },
    messages: [
      { from: "partner", text: "今天过得怎么样？" },
      { from: "me", text: "有点忙，但看到你就好啦。" },
    ],
    weeklyMemory: null,
    activeTab: "home",
    scenario: "完整主线",
    lastChange: "等待生成内测码",
    lastError: "",
    actionLog: [{ ok: true, text: "原型已启动 · 点击生成内测码" }],
  };
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function log(state: MvpState, text: string, ok = true): MvpState {
  state.actionLog.unshift({ ok, text });
  state.actionLog = state.actionLog.slice(0, 50);
  state.lastChange = ok ? text : state.lastChange;
  state.lastError = ok ? "" : text;
  return state;
}

function reject(state: MvpState, reason: string): MvpState {
  return log(state, `拒绝：${reason}`, false);
}

export function mvpReducer(previous: MvpState, action: Action): MvpState {
  const state = clone(previous);
  switch (action.type) {
    case "RESET":
      return initialState();

    case "ACCESS": {
      state.accessCode = randomAccessCode();
      state.accessGranted = true;
      state.screen = "welcome";
      return log(state, `已生成内测码 ${state.accessCode}`);
    }

    case "BACK_WELCOME":
      state.screen = "welcome";
      state.mode = null;
      return log(state, "返回欢迎页");

    case "CHOOSE_MODE":
      state.mode = action.mode;
      state.screen = action.mode === "creator" ? "profile" : "join-code";
      return log(state, action.mode === "creator" ? "选择创建关系" : "选择输入匹配码加入");

    case "ACCEPT_JOIN_CODE":
      if ((action.code || "").trim() !== DEMO_MATCH_CODE) {
        return reject(state, "匹配码无效（体验码 827416）");
      }
      state.screen = "profile";
      state.mode = "joiner";
      return log(state, "匹配码有效，继续完善资料");

    case "SUBMIT_PROFILE": {
      const nickname = (action.nickname || "").trim();
      if (!nickname) return reject(state, "请先填写昵称");
      state.viewer = { nickname, gender: action.gender || "female" };
      if (state.mode === "creator") {
        state.pairStatus = "waiting";
        state.screen = "waiting";
        return log(state, `${nickname} 创建关系，等待 TA 加入`);
      }
      state.partner = {
        nickname: "小宇",
        gender: action.gender === "female" ? "male" : "female",
      };
      state.pairStatus = "paired";
      state.screen = "app";
      state.activeTab = "messages";
      return log(state, `${nickname} 使用匹配码加入，直接进入聊天`);
    }

    case "PARTNER_JOINED":
      if (state.pairStatus !== "waiting") {
        return reject(state, "当前没有等待加入的关系");
      }
      state.partner = {
        nickname: action.nickname || "小宇",
        gender: state.viewer.gender === "female" ? "male" : "female",
      };
      state.pairStatus = "paired";
      state.screen = "app";
      state.activeTab = "messages";
      return log(state, `${state.partner.nickname} 已加入，直接进入聊天`);

    case "NAV_TAB":
      if (state.screen !== "app") {
        return reject(state, "完成匹配后才能切换主界面");
      }
      state.activeTab = action.tab;
      return log(
        state,
        `切换到${{ home: "家园", messages: "消息", tasks: "任务", profile: "我的" }[action.tab]}`,
      );

    case "MY_CONTRIBUTE":
      if (state.petStage === "hatched") {
        if (state.dailyEvent.completed) return reject(state, "今日共同任务已经完成");
        if (state.dailyEvent.myDone) return reject(state, "你已经贡献过，正在等待 TA");
        state.dailyEvent.myDone = true;
        return log(state, "我完成了今日贡献，等待 TA 接力");
      }
      if (state.currentEvent.completed) return reject(state, "当前孵化事件已经完成");
      if (state.currentEvent.myDone) return reject(state, "你已经完成本轮贡献");
      state.currentEvent.myDone = true;
      return log(state, `Day ${state.journeyDay}：我已贡献，等待 TA`);

    case "PARTNER_CONTRIBUTE":
      if (state.petStage === "hatched") {
        if (!state.dailyEvent.myDone) return reject(state, "需要先由我完成贡献");
        if (state.dailyEvent.partnerDone) return reject(state, "TA 已经贡献过");
        state.dailyEvent.partnerDone = true;
        state.dailyEvent.completed = true;
        state.intimacy += 12;
        state.traits.warm += 5;
        return log(state, "TA 完成接力：亲密度 +12，温暖 +5");
      }
      if (!state.currentEvent.myDone) return reject(state, "异步接力必须先由我贡献");
      if (state.currentEvent.partnerDone) return reject(state, "TA 已经完成本轮贡献");
      state.currentEvent.partnerDone = true;
      state.currentEvent.completed = true;
      state.streak += 1;
      state.intimacy += 8;
      state.traits.warm += state.journeyDay === 2 ? 8 : 3;
      state.traits.curious += state.journeyDay === 3 ? 8 : 2;
      state.petStage = (
        state.journeyDay === 1 ? "crack1" : state.journeyDay === 2 ? "crack2" : "ready"
      ) as PetStage;
      return log(state, `TA 完成 Day ${state.journeyDay} 接力：${EVENTS[state.journeyDay].reward}`);

    case "NEXT_EVENT":
      if (!state.currentEvent.completed) {
        return reject(state, "双方完成当前事件后才能进入下一天");
      }
      if (state.journeyDay >= 3) return reject(state, "第三天完成后应进入孵化");
      state.journeyDay += 1;
      state.currentEvent = {
        day: state.journeyDay,
        myDone: false,
        partnerDone: false,
        completed: false,
      };
      return log(state, `进入 Day ${state.journeyDay}：${EVENTS[state.journeyDay].title}`);

    case "HATCH":
      if (state.journeyDay < 3 || !state.currentEvent.completed || state.petStage !== "ready") {
        return reject(state, "必须完成三天共同事件才能孵化");
      }
      state.petStage = "hatched";
      state.traits.warm = Math.max(state.traits.warm, 16);
      state.traits.curious = Math.max(state.traits.curious, 12);
      state.activeTab = "home";
      return log(state, "宠物孵化！生成性格：温暖、好奇");

    case "PROPOSE_NAME":
      if (state.petStage !== "hatched") return reject(state, "宠物孵化后才能共同命名");
      if (state.petName) return reject(state, "宠物已经完成命名");
      if (!(action.name || "").trim()) return reject(state, "请输入名字");
      state.proposedName = action.name.trim();
      return log(state, `我提议命名为「${state.proposedName}」，等待 TA 确认`);

    case "CONFIRM_NAME":
      if (!state.proposedName) return reject(state, "需要先提出一个名字");
      state.petName = state.proposedName;
      state.messages.push({ from: "pet", text: `以后我就叫 ${state.petName} 啦！请多多关照～` });
      return log(state, `TA 确认共同命名：${state.petName}`);

    case "SEND_MESSAGE": {
      const text = (action.text || "").trim();
      if (!text) return reject(state, "消息不能为空");
      state.messages.push({ from: "me", text });
      const petHandle = state.petName || "Mochi";
      const mentioned =
        text.toLowerCase().includes(`@${petHandle}`.toLowerCase()) || text.includes("@宠物");
      if (mentioned) {
        const reply =
          state.petStage === "hatched"
            ? "你们都在叫我吗？我建议今晚各分享一件最想感谢对方的事 🐾"
            : "我还在蛋里听着呢，等我们完成共同任务再见面吧～";
        state.messages.push({ from: "pet", text: reply });
        return log(state, `消息已发送，@${petHandle} 触发宠物介入`);
      }
      return log(state, "普通情侣消息已发送，宠物未介入");
    }

    case "GENERATE_WEEKLY":
      if (state.petStage !== "hatched") return reject(state, "孵化后才会生成周回忆");
      state.weeklyMemory = {
        title: "我们的第一周",
        completed: state.streak + (state.dailyEvent.completed ? 1 : 0),
        preference: "更喜欢安静、有陪伴感的周末",
        observation: `${state.petName || "宠物"} 发现：你们很擅长在忙碌后回应彼此`,
        suggestion: "下周一起完成一次「交换歌单」任务",
      };
      state.activeTab = "profile";
      return log(state, "第七天周回忆已生成");

    case "LOAD_SCENARIO":
      return loadScenario(action.name);

    default:
      return reject(state, `未知动作 ${String(action)}`);
  }
}

function pairedBase(name: string): MvpState {
  const s = initialState();
  s.accessGranted = true;
  s.screen = "app";
  s.mode = "creator";
  s.viewer = { nickname: "小可", gender: "female" };
  s.partner = { nickname: "小宇", gender: "male" };
  s.pairStatus = "paired";
  s.scenario = name;
  s.actionLog = [{ ok: true, text: `已装载场景：${name}` }];
  s.lastError = "";
  return s;
}

export function loadScenario(name: string): MvpState {
  if (name === "完整主线") {
    const s = initialState();
    s.scenario = name;
    s.actionLog = [{ ok: true, text: "从生成内测码开始验证完整主线" }];
    return s;
  }
  if (name === "异步接力") {
    const s = pairedBase(name);
    s.activeTab = "tasks";
    s.currentEvent.myDone = true;
    s.lastChange = "我已贡献，等待 TA 异步接力";
    return s;
  }
  if (name === "宠物介入边界") {
    const s = pairedBase(name);
    s.petStage = "hatched";
    s.petName = "Mochi";
    s.journeyDay = 3;
    s.streak = 3;
    s.activeTab = "messages";
    s.lastChange = "分别发送普通消息与 @Mochi 消息";
    return s;
  }
  if (name === "非法状态/边界") {
    const s = pairedBase(name);
    s.activeTab = "home";
    s.lastChange = "尝试直接孵化、TA 抢跑或重复贡献";
    return s;
  }
  if (name === "第七天回忆") {
    const s = pairedBase(name);
    s.petStage = "hatched";
    s.petName = "Mochi";
    s.journeyDay = 3;
    s.streak = 3;
    s.traits = { warm: 21, curious: 14 };
    s.intimacy = 36;
    s.dailyEvent = { day: 0, myDone: true, partnerDone: true, completed: true };
    s.activeTab = "profile";
    s.lastChange = "点击生成周回忆";
    return s;
  }
  return initialState();
}

export const TAB_LABELS: Record<string, string> = {
  home: "家园",
  messages: "消息",
  tasks: "任务",
  profile: "我的",
};

export type { EventState, Gender, LogEntry, Mode, Person, PetStage, WeeklyMemory };
