-- Keep existing vectors intact while folders are reindexed with a new model.
-- Dimensions are recorded per folder and validated by the application on writes/queries.
-- An unconstrained vector permits old 2048-d and new 4096-d folders to coexist.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_attribute
        WHERE attrelid = 'public.embeddings'::regclass AND attname = 'vector' AND atttypmod <> -1
    ) THEN
        ALTER TABLE embeddings ALTER COLUMN vector TYPE vector;
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.carpetas'::regclass AND conname = 'carpetas_dimensiones_check'
    ) THEN
        ALTER TABLE carpetas DROP CONSTRAINT carpetas_dimensiones_check;
        ALTER TABLE carpetas ADD CONSTRAINT carpetas_dimensiones_supported
            CHECK (dimensiones BETWEEN 1 AND 16000);
    END IF;
END $$;
