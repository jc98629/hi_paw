export type Screen = "access" | "welcome" | "profile" | "join-code" | "waiting" | "app";
export type Mode = "creator" | "joiner" | null;
export type Gender = "female" | "male";
export type Tab = "home" | "messages" | "tasks" | "profile";
export type PetStage = "egg" | "crack1" | "crack2" | "ready" | "hatched";
export type PairStatus = "none" | "waiting" | "paired";

export type Person = {
  nickname: string;
  gender: Gender;
};

export type EventState = {
  day: number;
  myDone: boolean;
  partnerDone: boolean;
  completed: boolean;
};

export type ChatMessage = {
  from: "me" | "partner" | "pet";
  text: string;
};

export type WeeklyMemory = {
  title: string;
  completed: number;
  preference: string;
  observation: string;
  suggestion: string;
};

export type LogEntry = {
  ok: boolean;
  text: string;
};

export type MvpState = {
  screen: Screen;
  accessGranted: boolean;
  accessCode: string;
  mode: Mode;
  viewer: Person;
  partner: Person;
  pairStatus: PairStatus;
  matchCode: string;
  journeyDay: number;
  streak: number;
  petStage: PetStage;
  petName: string;
  proposedName: string;
  traits: { warm: number; curious: number };
  intimacy: number;
  currentEvent: EventState;
  dailyEvent: EventState;
  messages: ChatMessage[];
  weeklyMemory: WeeklyMemory | null;
  activeTab: Tab;
  scenario: string;
  lastChange: string;
  lastError: string;
  actionLog: LogEntry[];
};

export type Action =
  | { type: "RESET" }
  | { type: "ACCESS" }
  | { type: "BACK_WELCOME" }
  | { type: "CHOOSE_MODE"; mode: Exclude<Mode, null> }
  | { type: "ACCEPT_JOIN_CODE"; code: string }
  | { type: "SUBMIT_PROFILE"; nickname: string; gender?: Gender }
  | { type: "PARTNER_JOINED"; nickname?: string }
  | { type: "NAV_TAB"; tab: Tab }
  | { type: "MY_CONTRIBUTE" }
  | { type: "PARTNER_CONTRIBUTE" }
  | { type: "NEXT_EVENT" }
  | { type: "HATCH" }
  | { type: "PROPOSE_NAME"; name: string }
  | { type: "CONFIRM_NAME" }
  | { type: "SEND_MESSAGE"; text: string }
  | { type: "GENERATE_WEEKLY" }
  | { type: "LOAD_SCENARIO"; name: string };
