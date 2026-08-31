export type Gender = "female" | "male";

export type MemberSnapshot = {
  nickname: string;
  role: "a" | "b";
  gender: Gender | null;
};

export type PetStage = "egg_day_0" | "egg_day_1" | "egg_day_2" | "ready" | "hatched";

export type EventStatus = "active" | "one_side_done" | "completed";

export type EventChoice = {
  value: string;
  label: string;
  detail: string;
};

export type EventSnapshot = {
  id: string;
  type: string;
  status: EventStatus;
  day_index: number;
  title: string;
  prompt: string;
  reward: string;
  choices: EventChoice[];
  viewer_contributed: boolean;
  partner_contributed: boolean;
};

export type NameProposal = {
  value: string;
  by_me: boolean;
  by_nickname: string;
};

export type TraitSnapshot = {
  trait: string;
  label: string;
  level: number;
};

export type PersonalityTrait = {
  name: string;
  level: number;
};

export type PersonalityProfile = {
  active_traits: PersonalityTrait[];
  all_traits: PersonalityTrait[];
  profile_version: number;
  updated_at: string | null;
};

export type PetSnapshot = {
  stage: PetStage;
  name: string | null;
  name_proposal: NameProposal | null;
  rejected_proposal: NameProposal | null;
  appearance: { palette: string; ears: string } | null;
  traits: TraitSnapshot[];
  is_muted: boolean;
  personality: PersonalityProfile | null;
};

export type Journey = {
  days_settled: number;
  today_settled: boolean;
  waiting_next_day_unlock: boolean;
};

export type ChatBadge = {
  last_message_id: string | null;
  last_message_at: string | null;
};

export type AppSnapshot = {
  viewer: MemberSnapshot;
  pair: {
    id: string;
    status: "invited" | "active";
    members: MemberSnapshot[];
  };
  pet: PetSnapshot;
  current_event: EventSnapshot | null;
  active_days: number;
  journey: Journey | null;
  chat: ChatBadge | null;
};

export type ChatMessage = {
  id: string;
  sender_type: "user" | "pet" | "safety";
  sender_role: "a" | "b" | null;
  sender_nickname: string;
  content: string;
  created_at: string;
};

export type SendMessageResult = {
  user_message: ChatMessage;
  agent_message: ChatMessage | null;
  snapshot: AppSnapshot;
  replayed: boolean;
};

type ApiErrorBody = {
  error?: {
    code?: string;
    message?: string;
  };
};

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });
  const body = (await response.json()) as T & ApiErrorBody;
  if (!response.ok) {
    throw new ApiError(
      body.error?.message ?? "暂时无法完成这个操作，请稍后再试",
      response.status,
      body.error?.code ?? "UNKNOWN_ERROR",
    );
  }
  return body;
}

export type BootstrapResponse = {
  invite_code: string | null;
  snapshot: AppSnapshot;
};

export function createPair(nickname: string, gender?: Gender): Promise<BootstrapResponse> {
  return request("/api/v1/pairs", {
    method: "POST",
    body: JSON.stringify({ nickname, gender: gender ?? null }),
  });
}

export function joinPair(
  inviteCode: string,
  nickname: string,
  gender?: Gender,
): Promise<BootstrapResponse> {
  return request("/api/v1/pairs/join", {
    method: "POST",
    body: JSON.stringify({ invite_code: inviteCode, nickname, gender: gender ?? null }),
  });
}

export function getAppState(): Promise<AppSnapshot> {
  return request("/api/v1/app-state");
}

export function contribute(
  eventId: string,
  choice: string,
  idempotencyKey: string,
): Promise<{ snapshot: AppSnapshot; replayed: boolean }> {
  return request(`/api/v1/events/${eventId}/contributions`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ choice }),
  });
}

export function hatchPet(): Promise<{ snapshot: AppSnapshot; replayed: boolean }> {
  return request("/api/v1/pets/hatch", { method: "POST" });
}

export function proposePetName(name: string): Promise<{ snapshot: AppSnapshot }> {
  return request("/api/v1/pets/name", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export function rejectPetName(): Promise<{ snapshot: AppSnapshot }> {
  return request("/api/v1/pets/name/reject", { method: "POST" });
}

export function confirmPetName(): Promise<{ snapshot: AppSnapshot }> {
  return request("/api/v1/pets/name/confirm", { method: "POST" });
}

export function sendChatMessage(
  content: string,
  idempotencyKey: string,
): Promise<SendMessageResult> {
  return request("/api/v1/chat/messages", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ content }),
  });
}

export function fetchChatMessages(
  afterId?: string | null,
): Promise<{ messages: ChatMessage[] }> {
  const query = afterId ? `?after_id=${encodeURIComponent(afterId)}` : "";
  return request(`/api/v1/chat/messages${query}`);
}
