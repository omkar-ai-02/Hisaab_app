-- Migration 001: Enable required extensions
-- Run as: supabase db push

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";   -- for similarity/fuzzy search on name_aliases
