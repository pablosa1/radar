-- Modo automático (2026-12-09, decisión del usuario): lo nuevo de Google Maps entra directamente en el lote
-- principal, sin lote de barrido aparte. `por_enriquecer` dice que entró algo nuevo y falta enriquecer el lote
-- (sobrevive a cerrar el panel). `barrido_id` ya no se usa: si quedara algo en el lote de barrido de antes, el
-- modo automático lo pasa al principal en su primera vuelta.
ALTER TABLE automatico ADD COLUMN por_enriquecer INTEGER NOT NULL DEFAULT 0;
