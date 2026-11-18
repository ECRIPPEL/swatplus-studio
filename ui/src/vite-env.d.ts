/// <reference types="vite/client" />

interface ImportMetaEnv {
  // Set to "1" in `.env.development` to force `@/lib/client` to use the
  // in-memory mock adapter instead of calling the FastAPI backend.
  readonly VITE_USE_MOCK?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

// The desktop app's window (pywebview) exposes the launcher's API here.
interface Window {
  pywebview?: {
    api?: {
      pick_folder?: (directory?: string) => Promise<string | null>;
      pick_csv?: () => Promise<string | null>;
      pick_exe?: () => Promise<string | null>;
      save_csv?: (filename: string, content: string) => Promise<string | null>;
    };
  };
}
