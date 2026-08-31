import { defineConfig, devices } from "@playwright/test";

const localNoProxy = "127.0.0.1,localhost";
process.env.NO_PROXY = localNoProxy;
process.env.no_proxy = localNoProxy;

export default defineConfig({
  testDir: "./tests",
  timeout: 30_000,
  fullyParallel: false,
  workers: 1, // 各 spec 共享后端测试时钟(/dev/clock),并行会互相拨表,必须串行
  retries: 0,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:3000",
    trace: "retain-on-failure",
    ...devices["Pixel 7"],
  },
  webServer: [
    {
      command:
        "mkdir -p ./data && rm -f ./data/e2e.db && DATABASE_URL=sqlite:///./data/e2e.db ../.venv/bin/alembic upgrade head && DATABASE_URL=sqlite:///./data/e2e.db SESSION_SECRET=e2e-only-secret FRONTEND_ORIGIN=http://127.0.0.1:3000 HIPAW_ENABLE_DEV_CLOCK=1 MODEL_API_KEY= MODEL_BASE_URL= MODEL_NAME= ../.venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8010",
      cwd: "../backend",
      url: "http://127.0.0.1:8010/api/v1/health",
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: "npm run dev -- --webpack --hostname 127.0.0.1 --port 3000",
      cwd: ".",
      url: "http://127.0.0.1:3000",
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
