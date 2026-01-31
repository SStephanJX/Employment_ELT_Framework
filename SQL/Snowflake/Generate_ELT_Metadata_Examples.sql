USE [Employment]
GO

-- =============================================
-- Generate_ELT_SQL - Usage Examples
-- Author: Stephen T Stephan
-- Description: Examples of adding tables to the ELT pipeline
-- =============================================

---------------------------------------------------------------------------
-- WHAT THIS DOES:
--
-- The Generate_ELT_SQL stored procedure automates metadata creation by:
--   ✅ Reading your SQL Server table schema
--   ✅ Generating the SELECT statement for extraction
--   ✅ Generating the Snowflake CREATE TABLE DDL
--   ✅ Escaping special characters for safe storage
--   ✅ Inserting the metadata into dbo.ELT_CONTROL
--   ✅ Setting to_migrate = 1 (ready to extract)
--
-- You just provide the table name and primary key!
---------------------------------------------------------------------------

---------------------------------------------------------------------------
-- EXAMPLE 1: Simple Table (Full Load)
---------------------------------------------------------------------------
EXEC dbo.Generate_ELT_SQL
    @Database_Name = 'Employment',
    @Source_Schema = 'dbo',
    @Table_Name    = 'tblEmployeeInformation',
    @Primary_Key   = 'EmployeeID',
    @Load_Type     = 'FULL',
    @Where_Clause  = NULL;

---------------------------------------------------------------------------
-- EXAMPLE 2: Table with Filter (Incremental)
---------------------------------------------------------------------------
EXEC dbo.Generate_ELT_SQL
    @Database_Name = 'Employment',
    @Source_Schema = 'dbo',
    @Table_Name    = 'tblTransactions',
    @Primary_Key   = 'TransactionID',
    @Load_Type     = 'INCREMENTAL',
    @Where_Clause  = 'WHERE ModifiedDate >= ''2024-01-01''';

---------------------------------------------------------------------------
-- EXAMPLE 3: Large Table (Date Range Filter)
---------------------------------------------------------------------------
EXEC dbo.Generate_ELT_SQL
    @Database_Name = 'Employment',
    @Source_Schema = 'dbo',
    @Table_Name    = 'tblAuditLog',
    @Primary_Key   = 'AuditID',
    @Load_Type     = 'FULL',
    @Where_Clause  = 'WHERE LogDate >= DATEADD(YEAR, -1, GETDATE())';

---------------------------------------------------------------------------
-- EXAMPLE 4: Reference Table (Small, Full Load)
---------------------------------------------------------------------------
EXEC dbo.Generate_ELT_SQL
    @Database_Name = 'Employment',
    @Source_Schema = 'dbo',
    @Table_Name    = 'tblStates',
    @Primary_Key   = 'StateID',
    @Load_Type     = 'FULL',
    @Where_Clause  = NULL;

---------------------------------------------------------------------------
-- EXAMPLE 5: Table with Composite Key (Use first key column)
---------------------------------------------------------------------------
EXEC dbo.Generate_ELT_SQL
    @Database_Name = 'Employment',
    @Source_Schema = 'dbo',
    @Table_Name    = 'tblEmployeeSkills',
    @Primary_Key   = 'EmployeeID',  -- First part of composite key
    @Load_Type     = 'FULL',
    @Where_Clause  = NULL;

---------------------------------------------------------------------------
-- BULK ADD: Add Multiple Tables at Once
---------------------------------------------------------------------------

-- List of tables to add
DECLARE @TablesToAdd TABLE (
    TableName VARCHAR(128),
    PrimaryKey VARCHAR(128),
    LoadType VARCHAR(20)
);

INSERT INTO @TablesToAdd (TableName, PrimaryKey, LoadType) VALUES
    ('tblDepartments',      'DepartmentID',     'FULL'),
    ('tblProjects',         'ProjectID',        'FULL'),
    ('tblTimeEntries',      'TimeEntryID',      'INCREMENTAL'),
    ('tblBenefits',         'BenefitID',        'FULL'),
    ('tblPerformanceReviews', 'ReviewID',       'FULL');

-- Loop through and generate metadata for each
DECLARE @TableName VARCHAR(128);
DECLARE @PrimaryKey VARCHAR(128);
DECLARE @LoadType VARCHAR(20);

DECLARE table_cursor CURSOR FOR 
    SELECT TableName, PrimaryKey, LoadType FROM @TablesToAdd;

OPEN table_cursor;
FETCH NEXT FROM table_cursor INTO @TableName, @PrimaryKey, @LoadType;

WHILE @@FETCH_STATUS = 0
BEGIN
    PRINT '🔄 Generating metadata for: ' + @TableName;
    
    EXEC dbo.Generate_ELT_SQL
        @Database_Name = 'Employment',
        @Source_Schema = 'dbo',
        @Table_Name    = @TableName,
        @Primary_Key   = @PrimaryKey,
        @Load_Type     = @LoadType,
        @Where_Clause  = NULL;
    
    FETCH NEXT FROM table_cursor INTO @TableName, @PrimaryKey, @LoadType;
END;

CLOSE table_cursor;
DEALLOCATE table_cursor;

PRINT '✅ Bulk metadata generation complete!';

---------------------------------------------------------------------------
-- VERIFY: Check What Was Added
---------------------------------------------------------------------------
SELECT 
    Table_Name,
    Target_Schema,
    Load_Type,
    to_migrate,
    Is_Active,
    Sequence_Number,
    UTC_Created_Date
FROM dbo.ELT_CONTROL
ORDER BY UTC_Created_Date DESC;

---------------------------------------------------------------------------
-- NEXT STEPS:
--
-- 1. Review the generated metadata in ELT_CONTROL
-- 2. Verify the SQL_Query looks correct
-- 3. Test the Create_Table DDL in Snowflake (optional)
-- 4. Run the Python pipeline:
--      python extractor.py
--      python loader.py
--      python validator_enhanced.py
--
-- That's it! The table is now migrated to Snowflake! 🚀
---------------------------------------------------------------------------
