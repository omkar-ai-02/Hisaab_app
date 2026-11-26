-- Seed: demo data for recruiter demo
-- Run after migrations: make seed-db

-- Demo user (must match a real auth.users entry — replace UUID after creating test account)
-- INSERT INTO profiles (id, name, language, state) VALUES
--   ('00000000-0000-0000-0000-000000000001', 'Demo Worker', 'hi', 'Maharashtra');

-- Demo employer
-- INSERT INTO employers (id, user_id, name, name_aliases) VALUES
--   ('00000000-0000-0000-0000-000000000010',
--    '00000000-0000-0000-0000-000000000001',
--    'Sharma Madam',
--    ARRAY['sharma mam', 'sharma ji', 'sharma']);

-- Demo ledger entries (confirmed)
-- INSERT INTO ledger_entries (user_id, employer_id, work_date, hours, amount_earned, status) VALUES
--   ('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000010', CURRENT_DATE - 10, 8, 500, 'confirmed'),
--   ('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000010', CURRENT_DATE - 9,  8, 500, 'confirmed'),
--   ('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000010', CURRENT_DATE - 5,  4, 250, 'confirmed');

-- Instructions:
-- 1. Create a test user via Supabase Auth dashboard
-- 2. Copy their UUID, replace '00000000-0000-0000-0000-000000000001' above
-- 3. Uncomment all INSERT statements
-- 4. Run: supabase db seed --db-url $DATABASE_URL infra/supabase/seed.sql
SELECT 'Seed file ready — uncomment INSERTs after creating a test auth user' AS instructions;
