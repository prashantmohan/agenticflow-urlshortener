-- Adds an optional display title to links. Additive: existing rows keep working (title is NULL).
ALTER TABLE links ADD COLUMN title TEXT;
