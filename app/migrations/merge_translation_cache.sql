-- Migration: Merge transcript_translations into user_paid_translations
-- Run this in your Supabase SQL editor

-- 1. Add caching columns to the user_paid_translations table
ALTER TABLE user_paid_translations
ADD COLUMN IF NOT EXISTS translated_text TEXT,
ADD COLUMN IF NOT EXISTS source_language VARCHAR,
ADD COLUMN IF NOT EXISTS source_language_code VARCHAR;

-- 2. Drop the old table since we will no longer use it for caching
DROP TABLE IF EXISTS transcript_translations;
