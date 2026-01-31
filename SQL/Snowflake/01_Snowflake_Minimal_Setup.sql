-- ============================================================
-- MINIMAL Snowflake Setup for Employment ELT Framework
-- ============================================================
-- Purpose: Creates ONLY what's needed for the Python ETL pipeline
-- Note: Run with ACCOUNTADMIN role initially

-- 1. VERIFY CURRENT SESSION
SELECT 
    CURRENT_ROLE() AS current_role,
    CURRENT_WAREHOUSE() AS current_warehouse,
    CURRENT_DATABASE() AS current_database;

-- 2. CREATE DATABASE (IF NOT EXISTS)
CREATE DATABASE IF NOT EXISTS EMPLOYMENT_DW
  COMMENT = 'Target database for Employment ELT Framework migration';

-- 3. SWITCH TO NEW DATABASE
USE DATABASE EMPLOYMENT_DW;

-- 4. CREATE LANDING SCHEMA (ONLY SCHEMA NEEDED)
CREATE SCHEMA IF NOT EXISTS LANDING
  COMMENT = 'Landing zone for tables migrated from SQL Server';

-- 5. SWITCH TO LANDING SCHEMA FOR REMAINING OBJECTS
USE SCHEMA LANDING;

-- 6. CREATE STAGE FOR CSV UPLOADS (REQUIRED BY loader.py)
CREATE STAGE IF NOT EXISTS ELT_STAGE
  COMMENT = 'Stage for CSV file uploads from SQL Server'
  FILE_FORMAT = (TYPE = CSV 
                 SKIP_HEADER = 1 
                 FIELD_DELIMITER = ','
                 NULL_IF = ('NULL', 'null')
                 EMPTY_FIELD_AS_NULL = TRUE);

-- 7. VERIFY CREATION
SHOW DATABASES LIKE 'EMPLOYMENT_DW';
SHOW SCHEMAS IN DATABASE EMPLOYMENT_DW;
SHOW STAGES;

-- 8. FINAL VERIFICATION
SELECT 
    CURRENT_DATABASE() AS database,
    CURRENT_SCHEMA() AS schema,
    '✅ READY FOR ELT MIGRATION' AS status;