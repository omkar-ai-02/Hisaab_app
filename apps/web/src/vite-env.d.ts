/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_SUPABASE_URL: string
  readonly VITE_SUPABASE_ANON_KEY: string
  readonly VITE_LIVEKIT_URL: string
  readonly VITE_API_URL: string
  readonly VITE_PREWARM_MODE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
