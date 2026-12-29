-- Миграция системы клубного опыта (XP), уровней и ачивок Abhaz Band Hub (PR #6)
-- Безопасна для повторного запуска (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS public.user_gamification (
    telegram_id bigint PRIMARY KEY,
    total_xp integer NOT NULL DEFAULT 0,
    branch_progress jsonb NOT NULL DEFAULT '{}'::jsonb,
    unlocked_stages jsonb NOT NULL DEFAULT '{}'::jsonb,
    special_badges jsonb NOT NULL DEFAULT '[]'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.user_xp_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    telegram_id bigint NOT NULL,
    branch text,
    delta_value numeric,
    xp_awarded integer NOT NULL,
    reason text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_user_xp_log_telegram_created
    ON public.user_xp_log (telegram_id, created_at DESC);

ALTER TABLE public.user_gamification ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_xp_log ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'user_gamification'
          AND policyname = 'user_gamification_public_select'
    ) THEN
        CREATE POLICY user_gamification_public_select
            ON public.user_gamification
            FOR SELECT
            TO anon, authenticated
            USING (true);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'user_xp_log'
          AND policyname = 'user_xp_log_public_select'
    ) THEN
        CREATE POLICY user_xp_log_public_select
            ON public.user_xp_log
            FOR SELECT
            TO anon, authenticated
            USING (true);
    END IF;
END
$$;

GRANT SELECT ON public.user_gamification TO anon, authenticated;
GRANT SELECT ON public.user_xp_log TO anon, authenticated;
