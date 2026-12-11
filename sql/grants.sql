-- =====================================================================================================
-- grants.sql - the ExaCompare test user. Run as SYS (or a DBA with GRANT ANY OBJECT PRIVILEGE) on BOTH
-- systems, EF and HD, so the two sides are measured with the same privileges.
--
--   sqlplus / as sysdba @grants.sql
--
-- Change the user name, password and tablespace below. In a CDB, connect to the PDB first:
--   ALTER SESSION SET CONTAINER = <pdb>;
-- =====================================================================================================
DEFINE test_user = EXACMP
DEFINE test_tbs  = USERS

CREATE USER &test_user IDENTIFIED BY "Change_Me_123" DEFAULT TABLESPACE &test_tbs QUOTA UNLIMITED ON &test_tbs;

-- run tests and create the test table (Setup page)
GRANT CREATE SESSION, CREATE TABLE, CREATE SEQUENCE, CREATE PROCEDURE TO &test_user;

-- ---- option A: the simple way ---------------------------------------------------------------------
-- GRANT SELECT_CATALOG_ROLE TO &test_user;     -- or: GRANT SELECT ANY DICTIONARY TO &test_user;

-- ---- option B: only what ExaCompare reads ---------------------------------------------------------
-- session statistics, before and after each query
GRANT SELECT ON sys.v_$mystat               TO &test_user;
GRANT SELECT ON sys.v_$statname             TO &test_user;
GRANT SELECT ON sys.v_$sesstat              TO &test_user;
GRANT SELECT ON sys.v_$sess_time_model      TO &test_user;
GRANT SELECT ON sys.v_$session_event        TO &test_user;
-- the cursor's I/O columns and its plan (DBMS_XPLAN.DISPLAY_CURSOR needs the four views below)
GRANT SELECT ON sys.v_$sql                  TO &test_user;
GRANT SELECT ON sys.v_$session              TO &test_user;
GRANT SELECT ON sys.v_$sql_plan             TO &test_user;
GRANT SELECT ON sys.v_$sql_plan_statistics_all TO &test_user;
-- what the login card shows: RAC instances, storage cells and their software version, statistics_level
GRANT SELECT ON sys.gv_$instance            TO &test_user;
GRANT SELECT ON sys.v_$cell                 TO &test_user;
GRANT SELECT ON sys.v_$cell_config          TO &test_user;
GRANT SELECT ON sys.v_$parameter            TO &test_user;

-- ---- optional: "flush the buffer cache before each iteration" -------------------------------------
-- ALTER SYSTEM FLUSH BUFFER_CACHE affects every session on the instance. Grant it only on test systems.
-- GRANT ALTER SYSTEM TO &test_user;

-- ---- optional: exact row-source statistics in the plans --------------------------------------------
-- Without this, plans show estimates only, unless the run uses the GATHER_PLAN_STATISTICS hint option.
-- ALTER SYSTEM SET statistics_level = ALL SCOPE = MEMORY;
