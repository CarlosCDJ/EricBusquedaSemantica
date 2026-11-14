-- Only for eric_busqueda_semantica. Exact cosine search preserves all 2048 dimensions.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS carpetas (
    id UUID PRIMARY KEY,
    ruta TEXT NOT NULL UNIQUE,
    modelo TEXT NOT NULL,
    dimensiones INTEGER NOT NULL CHECK (dimensiones = 2048),
    configuracion JSONB NOT NULL,
    revision TEXT NOT NULL,
    estadisticas JSONB NOT NULL,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS elementos (
    id UUID PRIMARY KEY,
    carpeta_id UUID NOT NULL REFERENCES carpetas(id) ON DELETE CASCADE,
    ruta_relativa TEXT NOT NULL,
    archivo TEXT NOT NULL,
    pagina INTEGER NOT NULL CHECK (pagina >= 0),
    tipo TEXT NOT NULL CHECK (tipo IN ('photo', 'screenshot', 'pdf')),
    miniatura TEXT NOT NULL,
    huella TEXT NOT NULL,
    metadatos JSONB NOT NULL,
    UNIQUE (carpeta_id, ruta_relativa, pagina)
);

CREATE TABLE IF NOT EXISTS embeddings (
    id UUID PRIMARY KEY,
    elemento_id UUID NOT NULL REFERENCES elementos(id) ON DELETE CASCADE,
    modalidad TEXT NOT NULL CHECK (modalidad IN ('image', 'text')),
    orden INTEGER NOT NULL CHECK (orden >= 0),
    contenido TEXT NOT NULL DEFAULT '',
    vector VECTOR(2048) NOT NULL,
    UNIQUE (elemento_id, modalidad, orden)
);

CREATE INDEX IF NOT EXISTS elementos_carpeta_idx ON elementos(carpeta_id);
CREATE INDEX IF NOT EXISTS embeddings_elemento_idx ON embeddings(elemento_id);
