# SQL Server Setup Guide

This directory contains all SQL Server database objects required for the Employment ELT Framework.

---

## 📋 Prerequisites

- SQL Server 2019 or later
- `Employment` database (or customize to your database name)
- Appropriate permissions to create tables and stored procedures

---

## 🚀 Deployment Order

Execute scripts in the following order:

### 1. Create Tables (Schema)

```sql
-- Execute in this order:
```

**File:** `01_Schema/dbo.ELT_CONTROL.Table.sql`
```sql
-- Creates the metadata control table
-- This stores configuration for all tables to be migrated
```

**File:** `01_Schema/dbo.ELT_CONTROL_LOG.Table.sql`
```sql
-- Creates the audit log table
-- This tracks all extraction and load attempts
```

### 2. Create Stored Procedures

**File:** `02_StoredProcedures/dbo.Generate_ELT_SQL.StoredProcedure.sql`
```sql
-- Creates metadata generation stored procedure
-- Automatically generates SQL_Query and Snowflake DDL
-- CRITICAL: This automates metadata creation!
```

**File:** `02_StoredProcedures/dbo.Mark_Table_Migrated.StoredProcedure.sql`
```sql
-- Creates logging stored procedure
-- Used by extractor.py to log results
```

### 3. Insert Sample Data (Optional)

**File:** `03_SampleData/ELT_CONTROL_Sample_Insert.sql`
```sql
-- Sample INSERT statements for ELT_CONTROL
-- Customize for your tables
```

---

## 📊 Schema Overview

### ELT_CONTROL Table

**Purpose:** Metadata repository for table migration configuration

**Key Columns:**
- `Table_Name` - Source table name
- `SQL_Query` - Query to extract data
- `Create_Table` - Snowflake DDL (JSON/NVARCHAR)
- `to_migrate` - Flag (1 = include in migration)
- `Target_Schema` - Snowflake schema (e.g., 'LANDING')
- `Sequence_Number` - Execution order
- `Is_Active` - Enable/disable without deleting

### ELT_CONTROL_LOG Table

**Purpose:** Audit trail for all migration attempts

**Key Columns:**
- `ELT_CONTROL_ID` - Links to ELT_CONTROL
- `Rows_Extracted` - Logged by extractor.py
- `Rows_Loaded` - Logged by validator_enhanced.py
- `Status` - SUCCESS or FAILED
- `Start_Time_UTC` / `End_Time_UTC` - Timing metrics
- `Error_Message` - Failure details

---

## 🔧 Configuration Example

### Adding a New Table to Migrate (EASY WAY - RECOMMENDED!) ⭐

**Use the `Generate_ELT_SQL` stored procedure** to automatically create metadata:

```sql
-- This procedure automatically:
--   • Reads your table schema
--   • Generates the SQL_Query (SELECT statement)
--   • Generates the Snowflake DDL (CREATE TABLE)
--   • Inserts into ELT_CONTROL
--   • Sets to_migrate = 1

EXEC dbo.Generate_ELT_SQL
    @Database_Name = 'Employment',              -- Source database
    @Source_Schema = 'dbo',                     -- Source schema
    @Table_Name    = 'tblYourNewTable',         -- Table to add
    @Primary_Key   = 'YourTableID',             -- Primary key column
    @Load_Type     = 'FULL',                    -- FULL or INCREMENTAL
    @Where_Clause  = NULL;                      -- Optional filter
```

**That's it!** The table is now ready for migration. No manual DDL writing! 🎉

**Example with Filter:**
```sql
-- Only migrate recent records
EXEC dbo.Generate_ELT_SQL
    @Database_Name = 'Employment',
    @Source_Schema = 'dbo',
    @Table_Name    = 'tblTransactions',
    @Primary_Key   = 'TransactionID',
    @Load_Type     = 'INCREMENTAL',
    @Where_Clause  = 'WHERE ModifiedDate >= ''2024-01-01''';
```

### Adding a New Table Manually (Hard Way)

If you prefer to write your own SQL and DDL:

```sql
INSERT INTO dbo.ELT_CONTROL (
    Database_Name,
    Source_Schema,
    Table_Name,
    SQL_Query,
    Create_Table,
    Load_Type,
    to_migrate,
    Target_Database,
    Target_Schema,
    Target_Table,
    Sequence_Number,
    Is_Active,
    UTC_Created_Date,
    Created_By
)
VALUES (
    'Employment',                                    -- Source database
    'dbo',                                          -- Source schema
    'YOUR_TABLE_NAME',                              -- Source table
    'SELECT * FROM dbo.YOUR_TABLE_NAME',            -- Extraction query
    'CREATE TABLE "LANDING"."YOUR_TABLE_NAME" (    -- Snowflake DDL
        ID INT,
        NAME VARCHAR(100),
        CREATED_DATE TIMESTAMP
    )',
    'FULL',                                         -- Load type
    1,                                              -- to_migrate = YES
    'EMPLOYMENT_DW',                                -- Target database
    'LANDING',                                      -- Target schema (REQUIRED!)
    'YOUR_TABLE_NAME',                              -- Target table
    100,                                            -- Sequence (execution order)
    1,                                              -- Is_Active = YES
    GETUTCDATE(),                                   -- Created date
    SUSER_SNAME()                                   -- Created by
);
```

### Temporarily Disable a Table

```sql
-- Don't delete - just disable
UPDATE dbo.ELT_CONTROL
SET to_migrate = 0,
    Updated_By = SUSER_SNAME(),
    UTC_Updated_Date = GETUTCDATE()
WHERE Table_Name = 'YOUR_TABLE_NAME';
```

### Re-enable a Table

```sql
UPDATE dbo.ELT_CONTROL
SET to_migrate = 1,
    Updated_By = SUSER_SNAME(),
    UTC_Updated_Date = GETUTCDATE()
WHERE Table_Name = 'YOUR_TABLE_NAME';
```

---

## 📈 Monitoring Queries

### Check Recent Migrations

```sql
SELECT 
    c.Table_Name,
    l.Status,
    l.Rows_Extracted,
    l.Rows_Loaded,
    l.Start_Time_UTC,
    l.End_Time_UTC,
    DATEDIFF(SECOND, l.Start_Time_UTC, l.End_Time_UTC) AS Duration_Seconds
FROM dbo.ELT_CONTROL_LOG l
JOIN dbo.ELT_CONTROL c ON l.ELT_CONTROL_ID = c.ELT_CONTROL_ID
ORDER BY l.Created_Date_UTC DESC;
```

### Find Failed Migrations

```sql
SELECT 
    c.Table_Name,
    l.Error_Message,
    l.Created_Date_UTC
FROM dbo.ELT_CONTROL_LOG l
JOIN dbo.ELT_CONTROL c ON l.ELT_CONTROL_ID = c.ELT_CONTROL_ID
WHERE l.Status = 'FAILED'
ORDER BY l.Created_Date_UTC DESC;
```

### Data Integrity Check

```sql
-- Find mismatches between extracted and loaded counts
SELECT 
    c.Table_Name,
    l.Rows_Extracted,
    l.Rows_Loaded,
    l.Rows_Extracted - l.Rows_Loaded AS Discrepancy
FROM dbo.ELT_CONTROL_LOG l
JOIN dbo.ELT_CONTROL c ON l.ELT_CONTROL_ID = c.ELT_CONTROL_ID
WHERE l.Rows_Extracted != l.Rows_Loaded
  AND l.Status = 'SUCCESS';
```

### Tables Ready to Migrate

```sql
SELECT 
    Table_Name,
    Target_Schema,
    Target_Table,
    Sequence_Number
FROM dbo.ELT_CONTROL
WHERE to_migrate = 1 
  AND Is_Active = 1
ORDER BY Sequence_Number;
```

---

## 🔄 Maintenance

### Clean Up Old Logs (Optional)

```sql
-- Delete logs older than 90 days
DELETE FROM dbo.ELT_CONTROL_LOG
WHERE Created_Date_UTC < DATEADD(DAY, -90, GETUTCDATE());
```

### Reset for Fresh Migration

```sql
-- Clear all logs (CAUTION: Deletes audit history!)
DELETE FROM dbo.ELT_CONTROL_LOG;

-- Reset Last_Row_Count for all tables
UPDATE dbo.ELT_CONTROL
SET Last_Row_Count = NULL,
    Last_Successful_Run = NULL;
```

---

## ⚠️ Important Notes

1. **Target_Schema is REQUIRED**
   - Must be set for all tables (e.g., 'LANDING')
   - loader.py will fail if NULL

2. **Create_Table DDL**
   - Must be valid Snowflake DDL
   - Use double quotes for identifiers: `"LANDING"."TABLE_NAME"`
   - Test DDL in Snowflake before adding to ELT_CONTROL

3. **Sequence_Number**
   - Controls execution order
   - Use gaps (10, 20, 30...) for easy insertion later

4. **SQL_Query**
   - Should be SELECT statement
   - Can include WHERE clauses, JOINs, etc.
   - Will be executed as-is by extractor.py

---

## 📞 Support

For issues or questions about the SQL setup:
1. Check error messages in ELT_CONTROL_LOG
2. Verify Target_Schema is populated
3. Test SQL_Query and Create_Table DDL manually
4. Review execution order (Sequence_Number)

---

## 📝 Version History

- **v1.0** (2026-01-29) - Initial release
  - ELT_CONTROL table
  - ELT_CONTROL_LOG table
  - Mark_Table_Migrated stored procedure

---

*For the complete Employment ELT Framework documentation, see the main [README.md](../README.md)*
