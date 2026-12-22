// The UI's component and unit tests (`pnpm test`): Vitest in a jsdom
// window, with the app's own Vite setup (the `@/` alias, React). The test
// files sit beside the code they test, as `*.test.ts(x)`.
import { defineConfig, mergeConfig } from "vitest/config";
import viteConfig from "./vite.config";

export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: "jsdom",
      include: ["src/**/*.test.{ts,tsx}"],
      setupFiles: ["src/test/setup.ts"],
      restoreMocks: true,
    },
  })
);
