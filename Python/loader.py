"""
Employment ELT Framework - Snowflake Loader
Author: Stephen Stephan

Purpose:
    - Connect to Snowflake (EMPLOYMENT_DW.LANDING)
    - Read ELT_CONTROL metadata for extracted tables
    - Create tables in Snowflake using stored DDL
    - Stage CSV files using PUT
    - Load data using COPY INTO
    - Update ELT_CONTROL_LOG with load results
"""

import os
import pyodbc
import snowflake.connector
from dotenv import load_dotenv
from datetime import datetime
from pathlib import Path
import pandas as pd
import warnings

# Suppress pandas warnings
warnings.filterwarnings('ignore', message='pandas only supports SQLAlchemy')

# Load environment variables
load_dotenv()

# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------
OUTPUT_DIR = Path("output")
STAGE_NAME = "ELT_STAGE"

# ---------------------------------------------------------
# SQL Server Connection
# ---------------------------------------------------------
def get_sql_connection():
    """
    Creates SQL Server connection for logging back to ELT_CONTROL.
    """
    server = os.getenv('SQL_SERVER')
    database = os.getenv('SQL_DATABASE')
    trusted = os.getenv('SQL_TRUSTED_CONNECTION', 'no').lower() in ['yes', 'true', '1']
    
    if trusted:
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"Trusted_Connection=yes;"
            f"TrustServerCertificate=yes;"
        )
    else:
        username = os.getenv('SQL_USERNAME')
        password = os.getenv('SQL_PASSWORD')
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"UID={username};"
            f"PWD={password};"
            f"TrustServerCertificate=yes;"
        )
    
    try:
        conn = pyodbc.connect(conn_str)
        print(f"✅ Connected to SQL Server: {server}.{database}")
        return conn
    except Exception as ex:
        print(f"❌ Failed to connect to SQL Server: {ex}")
        raise


# ---------------------------------------------------------
# Snowflake Connection
# ---------------------------------------------------------
def get_snowflake_connection():
    """
    Creates Snowflake connection using environment variables.
    """
    try:
        conn = snowflake.connector.connect(
            account=os.getenv('SNOWFLAKE_ACCOUNT'),
            user=os.getenv('SNOWFLAKE_USER'),
            password=os.getenv('SNOWFLAKE_PASSWORD'),
            warehouse=os.getenv('SNOWFLAKE_WAREHOUSE'),
            database=os.getenv('SNOWFLAKE_DATABASE'),
            schema=os.getenv('SNOWFLAKE_SCHEMA'),
            role=os.getenv('SNOWFLAKE_ROLE'),
            authenticator=os.getenv('SNOWFLAKE_AUTHENTICATOR', 'snowflake')  # CRITICAL FOR YOUR SETUP
        )
        print(f"✅ Connected to Snowflake: {os.getenv('SNOWFLAKE_DATABASE')}.{os.getenv('SNOWFLAKE_SCHEMA')}")
        return conn
    except Exception as ex:
        print(f"❌ Failed to connect to Snowflake: {ex}")
        raise


# ---------------------------------------------------------
# Get tables ready to load
# ---------------------------------------------------------
def get_tables_to_load(sql_conn):
    """
    Retrieves ALL tables that have CSV files for loading.
    POC: Load everything that was extracted.
    """
    query = """
        SELECT 
            ELT_CONTROL_ID,
            Table_Name,
            Target_Schema,
            Target_Table,
            Create_Table,
            Load_Type
        FROM dbo.ELT_CONTROL
        WHERE Is_Active = 1
        ORDER BY Sequence_Number;
    """
    try:
        df = pd.read_sql(query, sql_conn)
        
        # Filter to tables with CSV files
        tables_to_load = []
        for _, row in df.iterrows():
            csv_file = OUTPUT_DIR / f"{row['Table_Name']}.csv"
            if csv_file.exists():
                tables_to_load.append(row)
        
        result_df = pd.DataFrame(tables_to_load) if tables_to_load else pd.DataFrame()
        print(f"📋 Found {len(result_df)} table(s) with CSV files ready for Snowflake")
        return result_df
    except Exception as ex:
        print(f"❌ Error reading ELT_CONTROL: {ex}")
        raise
    
# ---------------------------------------------------------
# Create table in Snowflake
# ---------------------------------------------------------
def create_snowflake_table(sf_conn, full_table_name, create_ddl):
    """
    Executes the CREATE TABLE DDL in Snowflake.
    """
    try:
        cursor = sf_conn.cursor()
        
        # Clean DDL (fix escaped quotes from SQL Server)
        clean_ddl = create_ddl.strip().replace('""', '"')
        
        # Remove trailing semicolon if present
        if clean_ddl.endswith(';'):
            clean_ddl = clean_ddl[:-1]
        
        print(f"  🔨 Creating table: {full_table_name}")
        
        # Execute DDL
        cursor.execute(clean_ddl)
        print(f"  ✅ Table created successfully")
        cursor.close()
        return True
    except Exception as ex:
        error_msg = str(ex).lower()
        # Check if table already exists
        if 'already exists' in error_msg or 'object already exists' in error_msg:
            print(f"  ℹ️  Table already exists (OK)")
            return True
        else:
            print(f"  ❌ Table creation error: {ex}")
            raise


# ---------------------------------------------------------
# Stage and load CSV file
# ---------------------------------------------------------
def load_csv_to_snowflake(sf_conn, full_table_name, raw_table_name, csv_path):
    """
    Stages CSV file and loads it into Snowflake table.
    """
    try:
        cursor = sf_conn.cursor()

        # Create stage if not exists
        print(f"  📦 Using stage: {STAGE_NAME}")
        cursor.execute(f"CREATE STAGE IF NOT EXISTS {STAGE_NAME} DIRECTORY = (ENABLE = TRUE);")

        # PUT file to stage - handle Windows path
        stage_path = raw_table_name.upper()
        print(f"  📤 Uploading {csv_path.name} to @{STAGE_NAME}/{stage_path}/...")
        
        # Fix Windows path for PUT command
        file_path = str(csv_path.absolute()).replace('\\', '/')
        put_sql = f"PUT 'file://{file_path}' @{STAGE_NAME}/{stage_path}/ AUTO_COMPRESS=FALSE OVERWRITE=TRUE;"
        cursor.execute(put_sql)

        # COPY INTO table with proper CSV options
        print(f"  📥 Loading data into {full_table_name}...")
        copy_sql = f"""
            COPY INTO {full_table_name}
            FROM @{STAGE_NAME}/{stage_path}/
            FILE_FORMAT = (
                TYPE = CSV
                FIELD_DELIMITER = ','
                FIELD_OPTIONALLY_ENCLOSED_BY = '"'
                SKIP_HEADER = 1
                NULL_IF = ('NULL', 'null', '')
                EMPTY_FIELD_AS_NULL = TRUE
                TRIM_SPACE = TRUE
                ERROR_ON_COLUMN_COUNT_MISMATCH = FALSE
            )
            PURGE = TRUE
            ON_ERROR = 'CONTINUE';
        """
        
        cursor.execute(copy_sql)
        
        # Get load results
        result = cursor.fetchone()
        rows_loaded = int(result[2]) if result else 0
        errors = int(result[4]) if result else 0
        
        if errors > 0:
            print(f"  ⚠️  Loaded {rows_loaded} rows with {errors} error(s)")
        else:
            print(f"  ✅ Loaded {rows_loaded} rows")
        
        cursor.close()
        return rows_loaded

    except Exception as ex:
        print(f"  ❌ Error loading data: {ex}")
        raise


# ---------------------------------------------------------
# Update SQL Server log
# ---------------------------------------------------------
def update_load_log(sql_conn, elt_control_id, rows_loaded, error_message=None):
    """
    Updates the most recent log entry with Rows_Loaded.
    """
    try:
        cursor = sql_conn.cursor()
        
        # Update the most recent log entry
        cursor.execute("""
            UPDATE dbo.ELT_CONTROL_LOG
            SET Rows_Loaded = ?,
                UTC_Updated_Date = SYSUTCDATETIME()
            WHERE ELT_CONTROL_ID = ?
              AND ELT_CONTROL_LOG_ID = (
                  SELECT MAX(ELT_CONTROL_LOG_ID) 
                  FROM dbo.ELT_CONTROL_LOG 
                  WHERE ELT_CONTROL_ID = ?
              );
        """, rows_loaded, elt_control_id, elt_control_id)
        
        # Also update ELT_CONTROL
        cursor.execute("""
            UPDATE dbo.ELT_CONTROL
            SET Last_Row_Count = ?,
                Last_Successful_Run = SYSUTCDATETIME(),
                UTC_Updated_Date = SYSUTCDATETIME()
            WHERE ELT_CONTROL_ID = ?;
        """, rows_loaded, elt_control_id)
        
        sql_conn.commit()
        cursor.close()
        print(f"  ✅ Updated load log in SQL Server")
        
    except Exception as ex:
        print(f"  ⚠️  Warning: Could not update load log: {ex}")


# ---------------------------------------------------------
# Load a single table
# ---------------------------------------------------------
def load_table(sql_conn, sf_conn, row_metadata):
    """
    Complete load process for a single table.
    """
    # Extract metadata
    elt_control_id = row_metadata["ELT_CONTROL_ID"]
    table_name = row_metadata["Table_Name"]
    target_schema = row_metadata.get("Target_Schema")
    target_table = row_metadata.get("Target_Table") or table_name
    create_ddl = row_metadata["Create_Table"]
    load_type = row_metadata["Load_Type"]
    
    print(f"\n{'='*60}")
    print(f"📦 Loading: {table_name}")
    print(f"   Target: {target_schema}.{target_table}")
    print(f"   Load Type: {load_type}")
    print(f"{'='*60}")
    
    csv_path = OUTPUT_DIR / f"{table_name}.csv"
    
    if not csv_path.exists():
        print(f"  ❌ CSV file not found: {csv_path}")
        return False

    # Validate Target_Schema
    if pd.isna(target_schema) or not target_schema:
        print(f"  ❌ ERROR: Target_Schema is NULL in ELT_CONTROL!")
        return False

    # Build fully-quoted Snowflake identifier
    full_table_name = f'"{target_schema.upper()}"."{target_table.upper()}"'
    
    print(f"  🎯 Snowflake Table: {full_table_name}")
    print(f"  📁 Source CSV: {csv_path.name}")

    try:
        # Step 1: Create table
        create_snowflake_table(sf_conn, full_table_name, create_ddl)
        
        # Step 2: Load data
        rows_loaded = load_csv_to_snowflake(sf_conn, full_table_name, target_table, csv_path)
        
        # Step 3: Update log
        update_load_log(sql_conn, elt_control_id, rows_loaded)
        
        return True
        
    except Exception as ex:
        error_msg = str(ex)
        print(f"  ❌ Error: {error_msg}")
        return False


# ---------------------------------------------------------
# Main execution
# ---------------------------------------------------------
def main():
    """
    Main entry point for the loader.
    """
    print("\n" + "="*60)
    print("🚀 Employment ELT Framework - Snowflake Loader")
    print("="*60)
    print(f"⏰ Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"🎯 Target: {os.getenv('SNOWFLAKE_DATABASE')}.{os.getenv('SNOWFLAKE_SCHEMA')}")
    
    # Check for CSV files
    csv_files = list(OUTPUT_DIR.glob("*.csv"))
    if not csv_files:
        print(f"\n❌ No CSV files found in {OUTPUT_DIR}")
        print("   Run extractor.py first to create CSV files.")
        return
    
    print(f"📁 Found {len(csv_files)} CSV files in output directory")
    
    try:
        # Connect to both systems
        sql_conn = get_sql_connection()
        sf_conn = get_snowflake_connection()
        
        # Get tables to load
        metadata = get_tables_to_load(sql_conn)
        
        if metadata.empty:
            print("\n⚠️  No tables marked for migration in ELT_CONTROL.")
            return
        
        # Validate Target_Schema
        missing_schema = metadata[metadata['Target_Schema'].isna()]
        if not missing_schema.empty:
            print(f"\n❌ ERROR: {len(missing_schema)} table(s) missing Target_Schema:")
            for _, row in missing_schema.iterrows():
                print(f"    - {row['Table_Name']}")
            print(f"\n💡 Fix: Update ELT_CONTROL.Target_Schema to 'LANDING'")
            return
        
        # Load each table
        success_count = 0
        fail_count = 0
        
        for _, row in metadata.iterrows():
            result = load_table(sql_conn, sf_conn, row)
            if result:
                success_count += 1
            else:
                fail_count += 1
        
        # Summary
        print("\n" + "="*60)
        print("📊 LOAD SUMMARY")
        print("="*60)
        print(f"  ✅ Successful: {success_count}")
        print(f"  ❌ Failed: {fail_count}")
        print(f"  🎯 Database: {os.getenv('SNOWFLAKE_DATABASE')}.{os.getenv('SNOWFLAKE_SCHEMA')}")
        
        if success_count == len(metadata) and success_count > 0:
            print(f"\n🎉 POC COMPLETE: All {success_count} tables loaded to Snowflake!")
            print("   Next: Validate data in Snowflake and test queries.")
        elif success_count > 0:
            print(f"\n⚠️  Partial success: {success_count}/{len(metadata)} tables loaded")
        
        print(f"\n⏰ Completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("="*60 + "\n")
        
        sql_conn.close()
        sf_conn.close()
        
    except Exception as ex:
        print(f"\n❌ FATAL ERROR: {ex}")
        raise


if __name__ == "__main__":
    main()