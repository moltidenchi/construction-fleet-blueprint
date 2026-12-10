-- Executable checks for schema.sql (run by CI against timescale/timescaledb-ha).
-- psql -v ON_ERROR_STOP=1 -f schema.sql -f test_schema.sql
\set QUIET on
SET client_min_messages = warning;

-- seed as owner (bypasses nothing: FORCE RLS applies to the owner too, so set context)
INSERT INTO app.asset_class VALUES ('excavator_crawler','earthmoving','{"productive_load_pct_min":30}');

CREATE TEMP TABLE ids AS SELECT gen_random_uuid() AS t1, gen_random_uuid() AS t2,
       gen_random_uuid() AS c1, gen_random_uuid() AS c2;
GRANT SELECT ON ids TO fleet_app;

-- the owner role also obeys FORCE RLS, so seed each tenant inside its own context
SELECT set_config('app.tenant_id', t1::text, false) FROM ids;
INSERT INTO app.tenant (tenant_id, name) SELECT t1, 'Synthetic Contractor A' FROM ids;
INSERT INTO app.customer (customer_id, tenant_id, name) SELECT c1, t1, 'Customer One' FROM ids;
INSERT INTO app.customer (customer_id, tenant_id, name) SELECT c2, t1, 'Customer Two' FROM ids;
INSERT INTO app.asset (tenant_id, code, asset_class, ownership)
  SELECT t1, 'EX-07', 'excavator_crawler', 'owned' FROM ids;
INSERT INTO app.delivery (tenant_id, customer_id, material, quantity, unit)
  SELECT t1, c1, 'C30/37 concrete', 8, 'm3' FROM ids UNION ALL
  SELECT t1, c2, 'gravel 0/32', 24, 't' FROM ids;

SELECT set_config('app.tenant_id', t2::text, false) FROM ids;
INSERT INTO app.tenant (tenant_id, name) SELECT t2, 'Synthetic Contractor B' FROM ids;
INSERT INTO app.asset (tenant_id, code, asset_class, ownership)
  SELECT t2, 'EX-07', 'excavator_crawler', 'rented_in' FROM ids;

-- ---------------------------------------------------------------- RLS isolation
SET ROLE fleet_app;
SELECT set_config('app.tenant_id', '', false);
DO $$ BEGIN
  IF (SELECT count(*) FROM app.asset) <> 0 THEN
    RAISE EXCEPTION 'no tenant context must see nothing';
  END IF;
END $$;

SELECT set_config('app.tenant_id', t1::text, false) FROM ids;
DO $$ BEGIN
  IF (SELECT count(*) FROM app.asset) <> 1 OR (SELECT count(*) FROM app.tenant) <> 1 THEN
    RAISE EXCEPTION 'tenant A must see exactly its own rows';
  END IF;
END $$;

-- writing a row for another tenant is rejected by WITH CHECK
DO $$ BEGIN
  INSERT INTO app.asset (tenant_id, code, asset_class, ownership)
    SELECT t2, 'SNEAK', 'excavator_crawler', 'owned' FROM ids;
  RAISE EXCEPTION 'cross-tenant insert should have failed';
EXCEPTION WHEN insufficient_privilege THEN NULL;
END $$;

-- customer scope: Customer One sees one of the two deliveries
SELECT set_config('app.customer_id', c1::text, false) FROM ids;
DO $$ BEGIN
  IF (SELECT count(*) FROM app.delivery) <> 1 THEN
    RAISE EXCEPTION 'customer must see only own deliveries';
  END IF;
END $$;
SELECT set_config('app.customer_id', '', false);

-- ---------------------------------------------------------------- hours ledger
INSERT INTO app.hours_ledger (tenant_id, asset_id, kind, period, productive_h, idle_h,
                              source, actor, evidence, idempotency_key)
SELECT t1, a.asset_id, 'usage',
       tstzrange('2026-03-02 06:00Z', '2026-03-02 16:00Z'), 6.5, 2.0,
       'j1939:65253', 'ingest', '{raw:1001}', 'EX-07:2026-03-02'
  FROM ids, app.asset a;

DO $$ BEGIN  -- overlapping usage for the same asset is impossible
  INSERT INTO app.hours_ledger (tenant_id, asset_id, kind, period, source, actor)
  SELECT t1, a.asset_id, 'usage', tstzrange('2026-03-02 12:00Z','2026-03-02 18:00Z'),
         'j1939', 'ingest' FROM ids, app.asset a;
  RAISE EXCEPTION 'overlap should have failed';
EXCEPTION WHEN exclusion_violation THEN NULL;
END $$;

INSERT INTO app.hours_ledger (tenant_id, asset_id, kind, productive_h, idle_h, source, actor,
                              reason, references_entry)
SELECT t1, u.asset_id, 'adjustment', -1.5, 1.5, 'manual', 'dispatcher-1',
       'warm-up logged as productive', u.entry_id
  FROM ids, app.hours_ledger u WHERE u.kind = 'usage';

DO $$ BEGIN  -- proposer cannot approve
  INSERT INTO app.hours_ledger (tenant_id, asset_id, kind, source, actor, references_entry)
  SELECT tenant_id, asset_id, 'approval', 'manual', 'dispatcher-1', entry_id
    FROM app.hours_ledger WHERE kind = 'adjustment';
  RAISE EXCEPTION 'four-eyes should have failed';
EXCEPTION WHEN raise_exception THEN
  IF SQLERRM NOT LIKE 'four-eyes%' THEN RAISE; END IF;
END $$;

DO $$ BEGIN
  IF (SELECT productive_h FROM app.effective_usage) <> 6.5 THEN
    RAISE EXCEPTION 'unapproved adjustment must not count';
  END IF;
END $$;

INSERT INTO app.hours_ledger (tenant_id, asset_id, kind, source, actor, references_entry)
SELECT tenant_id, asset_id, 'approval', 'manual', 'fleet-manager-1', entry_id
  FROM app.hours_ledger WHERE kind = 'adjustment';

DO $$ BEGIN
  IF (SELECT productive_h FROM app.effective_usage) <> 5.0
     OR (SELECT idle_h FROM app.effective_usage) <> 3.5 THEN
    RAISE EXCEPTION 'approved adjustment must count';
  END IF;
  IF (SELECT array_agg(seq ORDER BY seq) FROM app.hours_ledger) <> '{1,2,3}' THEN
    RAISE EXCEPTION 'seq must be gap-free per tenant';
  END IF;
END $$;

DO $$ BEGIN  -- app role has no UPDATE privilege on the ledger
  UPDATE app.hours_ledger SET productive_h = 9 WHERE seq = 1;
  RAISE EXCEPTION 'update should have failed';
EXCEPTION WHEN insufficient_privilege THEN NULL;
END $$;

RESET ROLE;
DO $$ BEGIN  -- even the owner is stopped by the trigger
  UPDATE app.hours_ledger SET productive_h = 9 WHERE seq = 1;
  RAISE EXCEPTION 'owner update should have failed';
EXCEPTION WHEN raise_exception THEN
  IF SQLERRM NOT LIKE 'hours_ledger is append-only%' THEN RAISE; END IF;
END $$;

-- chain verifies, also from a session in another time zone
SET TIME ZONE 'America/Santiago';
DO $$ BEGIN
  IF app.verify_ledger((SELECT t1 FROM ids)) IS NOT NULL THEN
    RAISE EXCEPTION 'ledger chain must verify';
  END IF;
END $$;

-- simulate tampering below the trigger (superuser disables triggers) -> detected
ALTER TABLE app.hours_ledger DISABLE TRIGGER ledger_no_update;
UPDATE app.hours_ledger SET productive_h = 9 WHERE seq = 1;
ALTER TABLE app.hours_ledger ENABLE TRIGGER ledger_no_update;
DO $$ BEGIN
  IF app.verify_ledger((SELECT t1 FROM ids)) IS DISTINCT FROM 1 THEN
    RAISE EXCEPTION 'tampering must be detected at seq 1';
  END IF;
END $$;

-- ---------------------------------------------------------------- telemetry + PostGIS
INSERT INTO app.position (tenant_id, asset_id, ts, device_id, geom, speed_kmh, ignition)
SELECT t1, a.asset_id, '2026-03-02 07:00Z', gen_random_uuid(),
       ST_GeogFromText('POINT(19.0402 47.4979)'), 0, true
  FROM ids, app.asset a WHERE a.tenant_id = t1;

INSERT INTO app.project (tenant_id, code, name) SELECT t1, 'P-12', 'Riverside' FROM ids;
INSERT INTO app.site (tenant_id, project_id, name, geofence)
SELECT t1, p.project_id, 'Riverside trench',
       ST_Multi(ST_Buffer(ST_GeogFromText('POINT(19.0402 47.4979)'), 300)::geometry)::geography
  FROM ids, app.project p;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM app.position p JOIN app.site s ON ST_Covers(s.geofence, p.geom)) THEN
    RAISE EXCEPTION 'position must be inside the geofence';
  END IF;
END $$;

-- telemetry: no direct access for the app role; tenant-filtered views only
SET ROLE fleet_app;
DO $$ BEGIN
  PERFORM count(*) FROM app.position;
  RAISE EXCEPTION 'direct hypertable read should have failed';
EXCEPTION WHEN insufficient_privilege THEN NULL;
END $$;
SELECT set_config('app.tenant_id', t2::text, false) FROM ids;
DO $$ BEGIN
  IF (SELECT count(*) FROM app.position_v) <> 0 THEN
    RAISE EXCEPTION 'tenant B must not see tenant A positions';
  END IF;
END $$;
SELECT set_config('app.tenant_id', t1::text, false) FROM ids;
DO $$ BEGIN
  IF (SELECT count(*) FROM app.position_v) <> 1 THEN
    RAISE EXCEPTION 'tenant A must see its position';
  END IF;
END $$;
RESET ROLE;

-- ingestion role can write telemetry but cannot read business tables
SET ROLE fleet_ingest;
DO $$ BEGIN
  PERFORM count(*) FROM app.invoice;
  RAISE EXCEPTION 'ingest role must not read invoices';
EXCEPTION WHEN insufficient_privilege THEN NULL;
END $$;
RESET ROLE;

\echo 'schema tests passed'
