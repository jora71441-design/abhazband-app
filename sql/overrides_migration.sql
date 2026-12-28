-- Миграция для системы быстрых правок (overrides) Abhaz Band Hub (PR #4)
-- Безопасна для повторного запуска (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS public.events_overrides (
    event_id text PRIMARY KEY,
    price_amount integer,
    price_label text,
    prepay_amount integer,
    cover_image text,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.tracks_overrides (
    track_id text PRIMARY KEY,
    komoot_url text,
    gpx_path text,
    title text,
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.events_overrides ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tracks_overrides ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'events_overrides'
          AND policyname = 'events_overrides_public_select'
    ) THEN
        CREATE POLICY events_overrides_public_select
            ON public.events_overrides
            FOR SELECT
            TO anon, authenticated
            USING (true);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'tracks_overrides'
          AND policyname = 'tracks_overrides_public_select'
    ) THEN
        CREATE POLICY tracks_overrides_public_select
            ON public.tracks_overrides
            FOR SELECT
            TO anon, authenticated
            USING (true);
    END IF;
END
$$;

GRANT SELECT ON public.events_overrides TO anon, authenticated;
GRANT SELECT ON public.tracks_overrides TO anon, authenticated;
